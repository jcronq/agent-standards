#!/usr/bin/env python3
"""Check, make and take apart aimago avatar files (aimago/README.md). Standard library only.

    python tools/aimago.py check <file.aimago or folder>     is it valid, and what can the bodies do?
    python tools/aimago.py pack <folder>                     make an avatar file, with its recipe
    python tools/aimago.py share <file or folder> <out>      the same without the recipe, to give away
    python tools/aimago.py unpack <file.aimago> <folder>     to work on it
    python tools/aimago.py export <file or folder> <folder>  only the bodies, for Blender, a game, a web page
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterator

import aivox
from aivox import Invalid

MIMETYPE = b"application/x-aimago+zip"
_TEXTS = Path(__file__).resolve().parents[1] / "aimago"
SCHEMA = json.loads((_TEXTS / "aimago.schema.json").read_text("utf-8"))
RECIPE = json.loads((_TEXTS / "recipe.schema.json").read_text("utf-8"))
DEFS = {**SCHEMA["$defs"], **RECIPE["$defs"]}
# aivox.problems looks definitions up by name. Those both standards have are the same (there is a test for it).
aivox.DEFS.update(DEFS)
#: bytes, pixels
PICTURE = (20 << 20, 50_000_000)
PREVIEW = (1 << 20, 2_000_000)
BODY = 200 << 20
USES = ("personal", "non-commercial", "commercial")
#: what a VRM 1.0 skeleton can't be without
BONES = ("hips", "spine", "head", *(side + bone for side in ("left", "right") for bone in (
    "UpperLeg", "LowerLeg", "Foot", "UpperArm", "LowerArm", "Hand")))
#: glTF extensions that change how a file is stored: whoever doesn't know them sees nothing
PACKED = {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression", "KHR_texture_basisu"}


# ---- pictures: the header only, nothing is decoded

def picture_size(data: bytes) -> tuple[str, int, int]:
    """Format, width and height."""
    try:
        if data[:16] == b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR":
            return ("png", *struct.unpack(">II", data[16:24]))
        if data[:2] == b"\xff\xd8":
            for marker, start, _ in _jpeg(data):
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    height, width = struct.unpack(">HH", data[start + 5:start + 9])
                    return "jpg", width, height
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            for name, start, end in _webp(data):
                body = data[start + 8:end]
                if name == b"VP8X":
                    return "webp", 1 + int.from_bytes(body[4:7], "little"), 1 + int.from_bytes(body[7:10], "little")
                if name == b"VP8L":
                    bits = int.from_bytes(body[1:5], "little")
                    return "webp", 1 + (bits & 0x3FFF), 1 + (bits >> 14 & 0x3FFF)
                if name == b"VP8 ":
                    width, height = struct.unpack("<HH", body[6:10])
                    return "webp", width & 0x3FFF, height & 0x3FFF
    except (struct.error, IndexError):
        pass
    raise Invalid("not a PNG, JPEG or WebP file")


def _png(data: bytes) -> Iterator[tuple[bytes, int, int]]:
    at = 8
    while at + 12 <= len(data):
        end = at + 12 + int.from_bytes(data[at:at + 4], "big")
        if end > len(data):
            raise Invalid("a PNG file that is cut off")
        yield data[at + 4:at + 8], at, end
        if data[at + 4:at + 8] == b"IEND":
            return
        at = end
    raise Invalid("a PNG file that is cut off")


def _jpeg(data: bytes) -> Iterator[tuple[int, int, int]]:
    """All segments up to the end mark (0xD9). The picture data belongs to the segment before it (0xDA)."""
    at = 2
    while at + 2 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:
            at += 1
            continue
        if marker == 0xD9:
            yield marker, at, at + 2
            return
        end = at + 2 + int.from_bytes(data[at + 2:at + 4], "big")
        if end < at + 4:
            break
        if marker == 0xDA:  # inside picture data, 0xFF is followed by 0 or by a restart mark
            while end + 1 < len(data) and (data[end] != 0xFF or data[end + 1] == 0 or 0xD0 <= data[end + 1] <= 0xD7):
                end += 1 if data[end] == 0xFF else max(1, data.find(b"\xff", end) - end)
        yield marker, at, end
        at = end
    raise Invalid("a JPEG file that is cut off or can't be read")


def _webp(data: bytes) -> Iterator[tuple[bytes, int, int]]:
    at, stop = 12, min(len(data), 8 + int.from_bytes(data[4:8], "little"))
    while at + 8 <= stop:
        size = int.from_bytes(data[at + 4:at + 8], "little")
        end = at + 8 + size + size % 2
        if at + 8 + size > len(data):
            raise Invalid("a WebP file that is cut off")
        yield data[at:at + 4], at, min(end, len(data))
        at = end


#: what a PNG needs to look right. Everything else can hold prompts, names, places or paths, and goes.
_PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"cICP", b"sBIT",
             b"pHYS", b"acTL", b"fcTL", b"fdAT"}
_WEBP_KEEP = {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}


def clean_picture(data: bytes) -> tuple[bytes, list[str]]:
    """The same picture without what is written in it. The pixels are not touched."""
    kind, _, _ = picture_size(data)
    gone: list[str] = []
    if kind == "png":
        out = [data[:8]]
        end = 8
        for name, at, end in _png(data):
            if name in _PNG_KEEP:
                out.append(data[at:end])
            else:
                what = name.decode("latin-1")
                if name in (b"tEXt", b"zTXt", b"iTXt"):
                    what += f" {data[at + 8:end - 4].split(bytes(1))[0][:40].decode('latin-1')!r}"
                gone.append(what)
        if end < len(data):
            gone.append("data after the end")
        return b"".join(out), gone
    if kind == "jpg":
        out = [data[:2]]
        end = 2
        for marker, at, end in _jpeg(data):
            other = 0xE1 <= marker <= 0xEF and marker != 0xEE and data[at + 4:at + 15] != b"ICC_PROFILE"
            if other or marker == 0xFE:
                gone.append("comment" if marker == 0xFE else f"APP{marker - 0xE0}")
            else:
                out.append(data[at:end])
        if end < len(data):
            gone.append("data after the end")
        return b"".join(out), gone
    parts = []
    for name, at, end in _webp(data):
        if name not in _WEBP_KEEP:
            gone.append(name.decode("latin-1").strip())
            continue
        part = bytearray(data[at:end])
        if name == b"VP8X":
            part[8] &= ~0x0C  # no longer says that there are EXIF and XMP
        parts.append(bytes(part))
    body = b"WEBP" + b"".join(parts)
    if len(data) > 8 + int.from_bytes(data[4:8], "little"):
        gone.append("data after the end")
    return b"RIFF" + len(body).to_bytes(4, "little") + body, gone


# ---- glTF

def _chunks(data: bytes) -> set[bytes]:
    found, at = set(), 12
    while at + 8 <= len(data):
        found.add(data[at + 4:at + 8])
        at += 8 + int.from_bytes(data[at:at + 4], "little")
    return found


def read_glb(data: bytes) -> tuple[dict[str, Any], bytes]:
    if len(data) < 20 or data[:4] != b"glTF" or struct.unpack("<II", data[4:12]) != (2, len(data)):
        raise Invalid("not a GLB file (glTF 2.0, binary), or cut off")
    chunks: dict[bytes, bytes] = {}
    at = 12
    while at + 8 <= len(data):
        size = int.from_bytes(data[at:at + 4], "little")
        if at + 8 + size > len(data):
            raise Invalid("a GLB file that is cut off")
        chunks.setdefault(data[at + 4:at + 8], data[at + 8:at + 8 + size])
        at += 8 + size
    doc = aivox._json(chunks.get(b"JSON", b""), "the JSON in the GLB file")
    if not isinstance(doc, dict):
        raise Invalid("a GLB file without content")
    return doc, chunks.get(b"BIN\0", b"")


def write_glb(doc: dict[str, Any], binary: bytes) -> bytes:
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    binary += bytes(-len(binary) % 4)
    out = struct.pack("<I4s", len(text), b"JSON") + text
    if binary:
        out += struct.pack("<I4s", len(binary), b"BIN\0") + binary
    return struct.pack("<4sII", b"glTF", 2, 12 + len(out)) + out


def _list(doc: dict[str, Any], name: str) -> list[dict[str, Any]]:
    found = doc.get(name, [])
    if not isinstance(found, list) or not all(isinstance(x, dict) for x in found):
        raise Invalid(f"a GLB file with broken {name}")
    return found


def clean_glb(data: bytes) -> tuple[bytes, list[str]]:
    """Cleans the pictures inside, and takes out extras, except for the names of the morph targets."""
    doc, binary = read_glb(data)
    gone: list[str] = []
    if _chunks(data) - {b"JSON", b"BIN\0"}:
        gone.append("parts that don't belong in a GLB")
    out = bytearray(binary)
    views = _list(doc, "bufferViews")
    for image in _list(doc, "images"):
        if "bufferView" not in image:
            raise Invalid("a GLB file with a picture that isn't in its binary part: can't be cleaned")
        view = views[image["bufferView"]]
        start = view.get("byteOffset", 0)
        end = start + view["byteLength"]
        clean, found = clean_picture(binary[start:end])
        if found:
            out[start:end] = clean + bytes(end - start - len(clean))
            view["byteLength"] = len(clean)
            gone += [f"picture {image.get('name', '')!r}: {x}" for x in found]

    def strip(value: Any) -> Any:
        if isinstance(value, list):
            return [strip(x) for x in value]
        if not isinstance(value, dict):
            return value
        new = {k: strip(v) for k, v in value.items() if k != "extras"}
        extras = value.get("extras")
        if extras is not None:
            names = extras.get("targetNames") if isinstance(extras, dict) else None
            if names is not None:
                new["extras"] = {"targetNames": names}
            if new.get("extras") != extras:
                gone.append("extras")
        return new
    doc = strip(doc)
    return (write_glb(doc, bytes(out)), gone) if gone else (data, [])


def morphs_of(doc: dict[str, Any]) -> set[str]:
    return {str(n) for m in _list(doc, "meshes") for n in (m.get("extras") or {}).get("targetNames", [])}


def clips_of(doc: dict[str, Any]) -> list[str]:
    return [a.get("name", "") for a in _list(doc, "animations")]


def _foreign(doc: dict[str, Any]) -> list[str]:
    return [str(x["uri"])[:80] for key in ("buffers", "images") for x in _list(doc, key)
            if "uri" in x and not str(x["uri"]).startswith("data:")]


# ---- reading

def read(path: Path) -> dict[str, bytes]:
    return aivox.read_folder(path, MIMETYPE) if path.is_dir() else aivox.read_zip(path, MIMETYPE)


def load(path: Path) -> tuple[dict[str, bytes], Any, Any]:
    """The files, avatar.json, and recipe.json if there is one."""
    files = read(path)
    if "avatar.json" not in files:
        raise Invalid("avatar.json is missing")
    avatar = aivox._json(files["avatar.json"], "avatar.json")
    return files, avatar, aivox._json(files["recipe.json"], "recipe.json") if "recipe.json" in files else None


def named(avatar: dict[str, Any]) -> set[str]:
    out = {r["file"] for r in avatar["look"]["references"]}
    if "preview" in avatar:
        out.add(avatar["preview"]["image"])
    if "file" in avatar.get("voice", {}):
        out.add(avatar["voice"]["file"])
    for b in avatar.get("bodies", []):
        if b["kind"] == "3d":
            out.add(b["file"])
            out |= {c["file"] for clips in b.get("movements", {}).values() for c in clips if "file" in c}
        else:
            out |= {layer["file"] for layer in b["layers"]}
    return out


def named_in_recipe(recipe: dict[str, Any] | None) -> set[str]:
    if recipe is None:
        return set()
    out = {d["file"] for d in recipe.get("documents", [])}
    for s in recipe["steps"]:
        out |= {*s["makes"], *s.get("from", [])}
        if "workflow" in s:
            out.add(s["workflow"])
    return out


# ---- the check

class Report:
    def __init__(self) -> None:
        self.wrong: list[str] = []
        self.notes: list[str] = []
        self.bodies: list[str] = []


def _names(body: dict[str, Any], at: str) -> list[str]:
    """propertyNames, which aivox.problems doesn't know."""
    return [f"{at}.{field}: {name!r} isn't in the vocabulary. Own names start with x-"
            for field, kind in (("expressions", "expression"), ("mouth", "mouth"), ("eyes", "eyes"),
                                ("movements", "movement"))
            for name in body.get(field, {}) if aivox.problems(name, DEFS[kind])]


def _structure(avatar: Any) -> list[str]:
    bodies = avatar.get("bodies") if isinstance(avatar, dict) else None
    if not isinstance(bodies, list):
        return aivox.problems(avatar, SCHEMA, "avatar.json")
    out = aivox.problems({**avatar, "bodies": []}, SCHEMA, "avatar.json")
    for i, body in enumerate(bodies):  # one by one, to say what is wrong and not only that it is
        at = f"avatar.json.bodies[{i}]"
        kind = body.get("kind") if isinstance(body, dict) else None
        if kind not in ("3d", "sprites"):
            out.append(f"{at}: kind must be 3d or sprites")
            continue
        found = aivox.problems(body, DEFS[f"body-{kind}"], at)
        out += found or _names(body, at)
    return out


def _picture(name: str, data: bytes, limits: tuple[int, int], out: Report) -> tuple[int, int]:
    size, pixels = limits
    try:
        if len(data) > size:
            raise Invalid("too big")
        kind, width, height = picture_size(data)
        if not name.lower().endswith((".jpg", ".jpeg") if kind == "jpg" else "." + kind):
            raise Invalid(f"is {kind.upper()}, but isn't called .{kind}")
        if not 0 < width * height <= pixels:
            raise Invalid(f"must have 1 to {pixels} pixels")
        _, gone = clean_picture(data)
    except Invalid as e:
        out.wrong.append(f"{name}: {e}")
        return 0, 0
    if gone:
        out.notes.append(f"{name}: has more in it than the picture ({', '.join(gone[:5])}). 'share' takes that out")
    return width, height


def _least(uses: list[str]) -> str:
    return min(uses, key=USES.index)


_NOT_FOR_MONEY = re.compile(r"(^|[^a-z])nc([^a-z]|$)|non-?\s?commercial|research", re.I)


def allowed(avatar: dict[str, Any], key: str, seen: tuple[str, ...] = ()) -> tuple[str, str]:
    """What a source allows, with everything it was made from, and who sets the limit."""
    source = avatar["sources"][key]
    found = [(source["use"], f"source {key!r} ({source['license']})")]
    found += [(m["use"], f"the model {m['name']} {m['version']} ({m['license']})") for m in source.get("models", [])]
    found += [allowed(avatar, k, (*seen, key)) for k in source.get("made_from", []) if k not in (*seen, key)]
    return min(found, key=lambda x: USES.index(x[0]))


def _rights(avatar: dict[str, Any], out: Report) -> None:
    sources = avatar["sources"]
    parts = [(r["file"], r["source"]) for r in avatar["look"]["references"]]
    parts += [(f"body {b['id']!r}", b["source"]) for b in avatar.get("bodies", [])]
    if "source" in avatar.get("voice", {}):
        parts.append(("voice", avatar["voice"]["source"]))
    bad = [(what, key) for what, key in parts if key not in sources]
    bad += [(f"source {k!r}", m) for k, s in sources.items() for m in s.get("made_from", []) if m not in sources]
    out.wrong += [f"{what}: source {key!r} isn't in sources" for what, key in bad]
    if bad:
        return
    for what, key in parts:
        use, why = allowed(avatar, key)
        if USES.index(use) < USES.index(avatar["use"]):
            out.notes.append(f"RIGHTS: the file is marked for {avatar['use']} use, but {what} is for {use} use only, "
                             f"because of {why}")
    for key, source in sources.items():
        for who, x in [(f"source {key!r}", source), *((f"the model {m['name']}", m) for m in source.get("models", []))]:
            if x["use"] == "commercial" and _NOT_FOR_MONEY.search(x["license"]):
                out.notes.append(f"RIGHTS: {who} says commercial use, but its licence is {x['license']!r}")
    if avatar["use"] == "commercial" and _NOT_FOR_MONEY.search(avatar["license"]):
        out.notes.append(f"RIGHTS: marked for commercial use, but the licence is {avatar['license']!r}")


def _body_3d(b: dict[str, Any], avatar: dict[str, Any], files: dict[str, bytes], out: Report) -> None:
    at = f"body {b['id']!r}"
    data = files[b["file"]]
    if len(data) > BODY:
        raise Invalid("too big")
    if not b["file"].lower().endswith("." + b["format"]):
        out.wrong.append(f"{at}: the file isn't called .{b['format']}")
    doc, _ = read_glb(data)
    _private(b["file"], doc, out)
    for uri in _foreign(doc):
        out.wrong.append(f"{at}: needs another file, {uri!r}. Everything must be in the GLB")
    required = doc.get("extensionsRequired", [])
    for name in sorted(PACKED & {str(x) for x in required}):
        out.notes.append(f"{at}: needs {name}. Not every program can open that")
    extensions = doc.get("extensions") or {}
    vrm = extensions.get("VRMC_vrm")
    can: dict[str, list[str]]
    if b["format"] == "vrm":
        for field in ("skeleton", "expressions", "mouth", "eyes"):
            if field in b:
                out.wrong.append(f"{at}: {field} is in the VRM already, and can't be here as well")
        if not isinstance(vrm, dict):
            raise Invalid("is VRM 0.x. Convert it to 1.0" if "VRM" in extensions else
                          "has no VRM data in it. Programs that don't know VRM lose it when they save. "
                          "Say format glb, and add skeleton and expressions")
        bones = vrm.get("humanoid", {}).get("humanBones", {})
        # Blender's add-on writes all presets, also the empty ones
        preset = {k for k, v in vrm.get("expressions", {}).get("preset", {}).items()
                  if any(v.get(x) for x in ("morphTargetBinds", "materialColorBinds", "textureTransformBinds"))}
        can = {"expressions": [x for x in DEFS["expression"]["anyOf"][0]["enum"] if x in preset],
               "mouth": [x for x in DEFS["mouth"]["enum"] if x in preset],
               "eyes": [x for x in DEFS["eyes"]["enum"] if x in preset]}
        _vrm_rights(at, vrm.get("meta", {}), avatar, out)
    else:
        if vrm is not None:
            out.notes.append(f"{at}: is a VRM. With format vrm its skeleton and expressions needn't be listed")
        names = [n.get("name") for n in _list(doc, "nodes")]
        for bone, node in b.get("skeleton", {}).items():
            if names.count(node) != 1:
                out.wrong.append(f"{at}: {bone} should be {node!r}, which is there {names.count(node)} times")
        bones = b.get("skeleton", {})
        there = morphs_of(doc)
        for field in ("expressions", "mouth", "eyes"):
            for name, value in b.get(field, {}).items():
                out.wrong += [f"{at}: {name} needs the morph target {m!r}, which isn't there"
                              for m in value["morphs"] if m not in there]
        can = {field: list(b.get(field, {})) for field in ("expressions", "mouth", "eyes")}
    if bones and (missing := [x for x in BONES if x not in bones]):
        out.wrong.append(f"{at}: the skeleton has no {', '.join(missing)}")
    if not bones:
        out.notes.append(f"{at}: no skeleton is named, so only its own movements work")
    for name, clips in b.get("movements", {}).items():
        for c in clips:
            there_ = clips_of(doc)
            if "file" in c:
                try:
                    other, _ = read_glb(files[c["file"]])
                except Invalid as e:
                    raise Invalid(f"{c['file']}: {e}") from e
                there_ = clips_of(other)
                if _foreign(other):
                    out.wrong.append(f"{c['file']}: needs another file")
                if c["file"].lower().endswith(".vrma") and "VRMC_vrm_animation" not in (other.get("extensions") or {}):
                    out.wrong.append(f"{c['file']}: isn't a VRM animation")
            elif b["format"] == "vrm":
                out.notes.append(f"{at}: VRM programs ignore movements inside a VRM. Put {name} in a .vrma file")
            if "clip" in c and there_.count(c["clip"]) != 1:
                out.wrong.append(f"{at}: {name} needs the movement {c['clip']!r}, which is there "
                                 f"{there_.count(c['clip'])} times")
            elif not there_:
                out.wrong.append(f"{at}: {name}: there is no movement in {c['file']}")
    springs = (extensions.get("VRMC_springBone") or {}).get("springs", [])
    _can(b, {**can, "springs": [str(len(springs))] if springs else []}, out)


def _vrm_rights(at: str, meta: dict[str, Any], avatar: dict[str, Any], out: Report) -> None:
    """What is missing in a VRM is forbidden there."""
    if avatar["use"] == "personal":
        return
    if meta.get("allowRedistribution", False) is not True:
        out.notes.append(f"RIGHTS: {at}: the VRM itself doesn't allow passing it on (allowRedistribution)")
    if meta.get("avatarPermission", "onlyAuthor") != "everyone":
        out.notes.append(f"RIGHTS: {at}: the VRM itself is not for everyone (avatarPermission)")
    if avatar["use"] == "commercial" and meta.get("commercialUsage", "personalNonProfit") != "corporation":
        out.notes.append(f"RIGHTS: {at}: marked for commercial use, but the VRM itself says "
                         f"{meta.get('commercialUsage', 'personalNonProfit')} (commercialUsage)")


def _can(b: dict[str, Any], can: dict[str, list[str]], out: Report) -> None:
    can = {**can, "movements": list(b.get("movements", {}))}
    told = "; ".join(f"{k}: {', '.join(v)}" for k, v in can.items() if v)
    out.bodies.append(f"body {b['id']!r} ({b.get('format', b['kind'])}): {told or 'no expressions, no movements'}")


def _body_sprites(b: dict[str, Any], sizes: dict[str, tuple[int, int]], out: Report) -> None:
    at = f"body {b['id']!r}"
    width, height = b["cell"]
    count: dict[str, int] = {}
    for layer in b["layers"]:
        w, h = sizes[layer["file"]]
        if layer["name"] in count:
            out.wrong.append(f"{at}: two layers are called {layer['name']!r}")
        if w % width or h % height or not w * h:
            out.wrong.append(f"{at}: {layer['file']} ({w} x {h}) can't be cut into cells of {width} x {height}")
        count[layer["name"]] = (w // width) * (h // height)
    first = b["layers"][0]["name"]
    for field in ("expressions", "mouth", "eyes"):
        for name, cells in b.get(field, {}).items():
            out.wrong += [f"{at}: {name}: there is no cell {n} in a layer {layer!r}"
                          for layer, n in cells.items() if n >= count.get(layer, 0)]
    if len(b["layers"]) > 1:
        rest = b.get("expressions", {}).get("neutral", {})
        out.wrong += [f"{at}: expression neutral must name a cell of the layer {x['name']!r}"
                      for x in b["layers"][1:] if x["name"] not in rest]
    for name, clips in b["movements"].items():
        for c in clips:
            n = len(c["frames"])
            out.wrong += [f"{at}: {name}: there is no cell {f}" for f in c["frames"] if f >= count[first]]
            if len(c.get("ms", [0])) not in (1, n) or len(c.get("shift", c["frames"])) != n:
                out.wrong.append(f"{at}: {name}: ms needs one number or one per frame, shift one pair per frame")
    _can(b, {field: list(b.get(field, {})) for field in ("expressions", "mouth", "eyes")}, out)


_PATH = re.compile(r"""(^|[\s"'=(])(/(home|Users|root|mnt|media|workspace|tmp|opt|var|data)/|[A-Za-z]:[\\/](?!/)|~/|\\\\\w)|file://""")
_KEY = re.compile(r"\b(sk-[\w-]{16,}|hf_\w{16,}|gh[pousr]_\w{16,}|github_pat_\w{16,}|AKIA[0-9A-Z]{16}|xox[abp]-[\w-]{10,}"
                  r"|eyJ[\w-]{10,}\.[\w-]{10,}\.)|-----BEGIN [A-Z ]*PRIVATE KEY", re.ASCII)
_KEY_NAME = re.compile(r"^(.*[_-])?(api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|password|passwd|authorization)$", re.I)
_RUNS = re.compile(r"exec|eval|python|script|shell|command|subprocess", re.I)


def _strings(value: Any, key: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, str(k))
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, key)


def _private(name: str, value: Any, out: Report) -> None:
    """Says where, and never what."""
    paths = 0
    for key, text in _strings(value):
        if _KEY.search(text) or _KEY_NAME.match(key) and text.strip():
            out.wrong.append(f"{name}: {key!r} looks like a key or a password. Take it out, and make it invalid")
        paths += bool(_PATH.search(text))
    if paths:
        out.notes.append(f"{name}: {paths} paths of somebody's computer are in it")


def nodes_of(graph: Any) -> set[str]:
    """The kinds of nodes in a ComfyUI workflow, in either of its two forms."""
    if not isinstance(graph, dict):
        return set()
    if isinstance(graph.get("nodes"), list):
        inner = graph.get("definitions")
        inner = inner.get("subgraphs", []) if isinstance(inner, dict) else []
        own = {str(s["id"]) for s in inner if isinstance(s, dict) and "id" in s}
        found = {str(n["type"]) for g in [graph, *inner] if isinstance(g, dict) and isinstance(g.get("nodes"), list)
                 for n in g["nodes"] if isinstance(n, dict) and "type" in n}
        return found - own
    return {str(n["class_type"]) for n in graph.values() if isinstance(n, dict) and "class_type" in n}


def _recipe(recipe: dict[str, Any], avatar: dict[str, Any], files: dict[str, bytes], out: Report) -> None:
    _private("recipe.json", recipe, out)
    tools = recipe.get("tools", {})
    steps = recipe["steps"]
    used = [(f"step {s['id']!r}", s["tool"]) for s in steps if "tool" in s]
    used += [(f"{key}[{i}]", x["tool"]) for key in ("parameters", "documents")
             for i, x in enumerate(recipe.get(key, [])) if "tool" in x]
    out.wrong += [f"recipe.json: {what}: tool {t!r} isn't in tools" for what, t in used if t not in tools]
    ids = [s["id"] for s in steps]
    out.wrong += [f"recipe.json: two steps are called {i!r}" for i in sorted({i for i in ids if ids.count(i) > 1})]
    refused = {f for s in steps if s.get("approved") is False for f in s["makes"]}
    out.wrong += [f"{f}: was not approved, so it can't describe the look" for f in sorted(refused & named(avatar))]
    known = {n for t in tools.values() for n in t.get("nodes", [])}
    for name in sorted({s["workflow"] for s in steps if "workflow" in s} & files.keys()):
        graph = aivox._json(files[name], name)
        _private(name, graph, out)
        kinds = nodes_of(graph)
        if not kinds:
            out.notes.append(f"{name}: not a ComfyUI workflow, so its nodes were not looked at")
        if unknown := sorted(kinds - known):
            out.notes.append(f"{name}: no tool says it brings the nodes {', '.join(unknown)}")
        if runs := sorted(k for k in kinds if _RUNS.search(k)):
            out.notes.append(f"{name}: DANGER: nodes that may run code: {', '.join(runs)}")


def _voice(name: str, data: bytes, out: Report) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "voice.aivox"
        path.write_bytes(data)
        wrong, _ = aivox.check(path)
    out.wrong += [f"{name}: {x}" for x in wrong]


def check(path: Path) -> Report:
    out = Report()
    try:
        files, avatar, recipe = load(path)
        out.wrong = _structure(avatar)
        if recipe is not None:
            out.wrong += aivox.problems(recipe, RECIPE, "recipe.json")
        if out.wrong:
            return out
        both = named(avatar) | named_in_recipe(recipe)
        out.wrong = [f"{name}: is missing" for name in sorted(both - files.keys())]
        if out.wrong:
            return out
        _private("avatar.json", avatar, out)
        if (avatar["depicts"] == "person") != ("person" in avatar):
            out.wrong.append("avatar.json: person goes with depicts: person, and only with that")
        _rights(avatar, out)
        sizes: dict[str, tuple[int, int]] = {}
        pictures = {r["file"]: PICTURE for r in avatar["look"]["references"]}
        pictures |= {x["file"]: PICTURE for b in avatar.get("bodies", []) for x in b.get("layers", [])}
        if "preview" in avatar:
            pictures[avatar["preview"]["image"]] = PREVIEW
        else:
            out.notes.append("better with a preview, so that people can see whom they choose")
        for name, limits in pictures.items():
            sizes[name] = _picture(name, files[name], limits, out)
        ids = [b["id"] for b in avatar.get("bodies", [])]
        if len(ids) != len(set(ids)):
            out.wrong.append("avatar.json: two bodies have the same id")
        for b in avatar.get("bodies", []):
            try:
                if b["kind"] == "sprites":
                    _body_sprites(b, sizes, out)
                else:
                    _body_3d(b, avatar, files, out)
            except Invalid as e:
                out.wrong.append(f"body {b['id']!r}: {e}")
            except (AttributeError, KeyError, TypeError, IndexError, ValueError):
                out.wrong.append(f"body {b['id']!r}: a GLB file that isn't built as glTF says")
        if "file" in avatar.get("voice", {}):
            _voice(avatar["voice"]["file"], files[avatar["voice"]["file"]], out)
        if recipe is not None:
            _recipe(recipe, avatar, files, out)
        out.notes += [f"{name}: not named anywhere, players ignore it"
                      for name in sorted(files.keys() - both - {"avatar.json", "recipe.json", "mimetype"})]
    except Invalid as e:
        out.wrong.append(str(e))
    return out


def _valid(path: Path) -> tuple[Report, dict[str, bytes], Any, Any]:
    report = check(path)
    if report.wrong:
        raise Invalid("\n".join(report.wrong))
    return report, *load(path)


# ---- making

def _write(files: dict[str, bytes], out: Path) -> None:
    first = [n for n in ("avatar.json", "recipe.json") if n in files]
    with zipfile.ZipFile(out, "w") as z:
        for name in ["mimetype", *first, *sorted(files.keys() - {"mimetype", *first})]:
            entry = zipfile.ZipInfo(name)  # a fixed date, so the same avatar gives the same file
            entry.external_attr = 0o644 << 16
            entry.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            z.writestr(entry, MIMETYPE if name == "mimetype" else files[name])


def pack(folder: Path, out: Path) -> Report:
    report, files, avatar, recipe = _valid(folder)
    keep = {"avatar.json", "recipe.json"} | named(avatar) | named_in_recipe(recipe)
    _write({n: d for n, d in files.items() if n in keep}, out)
    return report


def _secret_texts(files: dict[str, bytes], recipe: dict[str, Any]) -> set[str]:
    """What must not be found in the shared file: prompts, notes, and sentences in workflows."""
    texts = {s[key] for s in recipe["steps"] for key in ("prompt", "negative_prompt", "note") if key in s}
    for name in {s["workflow"] for s in recipe["steps"] if "workflow" in s}:
        texts |= {t for _, t in _strings(aivox._json(files[name], name)) if " " in t}
    return {t.strip() for t in texts if len(t.strip()) >= 12}


def share(path: Path, out: Path) -> list[str]:
    """Writes the file without the recipe. Returns what was taken out. Sources and their limits stay."""
    _, files, avatar, recipe = _valid(path)
    if avatar["use"] == "personal":
        raise Invalid("the file is marked for personal use, so it can't be given away. Nothing was written")
    keep = {"avatar.json"} | named(avatar)
    gone = [f"{n}: taken out" for n in sorted((named_in_recipe(recipe) | {"recipe.json"}) & files.keys() - keep)]
    new = {n: d for n, d in files.items() if n in keep}
    for name, data in new.items():
        found: list[str] = []
        if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            new[name], found = clean_picture(data)
        elif name.lower().endswith((".glb", ".vrm", ".vrma")):
            new[name], found = clean_glb(data)
        gone += [f"{name}: {x} taken out" for x in found]
    # A last look, because there may be places nobody thought of.
    for text in _secret_texts(files, recipe) if recipe else ():
        forms = {text.encode(), json.dumps(text)[1:-1].encode(), json.dumps(text, ensure_ascii=False)[1:-1].encode()}
        for name, data in new.items():
            if any(f in data for f in forms):
                raise Invalid(f"{name}: a prompt, a note or a text from a workflow is still in it. Nothing was written")
    _write(new, out)
    return gone


def _save(files: dict[str, bytes], folder: Path) -> None:
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise Invalid(f"{folder} is there already, and not empty")
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def unpack(path: Path, folder: Path) -> None:
    if path.is_dir():
        raise Invalid(f"{path} is a folder already")
    _save(read(path), folder)


def export(path: Path, folder: Path, only: str | None = None) -> list[str]:
    """The bodies as plain files, each in its own folder, with its part of avatar.json next to it."""
    _, files, avatar, _ = _valid(path)
    bodies = [b for b in avatar.get("bodies", []) if only in (None, b["id"])]
    if not bodies:
        raise Invalid(f"there is no body {only!r}" if only else "there are no bodies in it")
    out: dict[str, bytes] = {}
    for b in bodies:
        for name in sorted(named({"look": {"references": []}, "bodies": [b]})):
            out[f"{b['id']}/{name}"] = files[name]
        out[f"{b['id']}/body.json"] = (json.dumps(b, ensure_ascii=False, indent=2) + "\n").encode()
    _save(out, folder)
    return sorted(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True, metavar="check | pack | share | unpack | export")
    sub.add_parser("check", help="is it valid?").add_argument("path", type=Path)
    p = sub.add_parser("pack", help="make an avatar file out of a folder, with its recipe")
    p.add_argument("path", type=Path)
    p.add_argument("out", type=Path, nargs="?", help="default: the folder's name with .aimago")
    for name, text in (("share", "the same without the recipe, to give away"), ("unpack", "to work on it"),
                       ("export", "only the bodies")):
        p = sub.add_parser(name, help=text)
        p.add_argument("path", type=Path)
        p.add_argument("out", type=Path)
        if name == "export":
            p.add_argument("--body", help="id of a body (default: all)")
    a = ap.parse_args(argv)
    say = aivox._plain
    try:
        if a.do == "check":
            r = check(a.path)
            for head, lines in (("", r.bodies), ("note: ", r.notes), ("wrong: ", r.wrong)):
                for line in lines:
                    print(say(head + line))
            print("not valid" if r.wrong else "valid")
            return 1 if r.wrong else 0
        if a.do == "pack":
            if not a.path.is_dir():
                raise Invalid(f"{a.path} is not a folder")
            folder = a.path.resolve()
            a.out = a.out or folder.with_name(folder.name + ".aimago")
            lines = ["note: " + x for x in pack(a.path, a.out).notes]
        elif a.do == "share":
            lines = share(a.path, a.out)
            lines += ["note: " + x for x in check(a.out).notes]
        elif a.do == "export":
            lines = export(a.path, a.out, a.body)
        else:
            unpack(a.path, a.out)
            lines = []
    except (Invalid, OSError) as e:
        for line in str(e).splitlines():
            print(say(line), file=sys.stderr)
        return 1
    for line in lines:
        print(say(line))
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
