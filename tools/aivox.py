#!/usr/bin/env python3
"""Get, check and make aivox voice files (aivox/README.md). Standard library only.

    python tools/aivox.py get <address of a catalog>        what voices there are
    python tools/aivox.py get <address of a catalog>#<id>   get one
    python tools/aivox.py check <file.aivox, folder or catalog.json>
    python tools/aivox.py pack <folder>                     make a voice file
    python tools/aivox.py catalog <folder>                  make a catalog of the voice files in it
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import os
import re
import stat
import struct
import sys
import tempfile
import urllib.error
import urllib.request
import wave
import zipfile
import zlib
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import quote, unquote, urldefrag, urljoin, urlsplit

import picture

MIMETYPE = b"application/x-aivox+zip"
_TEXTS = Path(__file__).resolve().parents[1] / "aivox"
SCHEMA = json.loads((_TEXTS / "voice.schema.json").read_text("utf-8"))
CATALOG = json.loads((_TEXTS / "catalog.schema.json").read_text("utf-8"))
DEFS = {**SCHEMA["$defs"], **CATALOG["$defs"]}
VERSION = SCHEMA["properties"]["aivox"]["const"]
MAX_ENTRIES, MAX_JSON, MAX_ALL = 1000, 1 << 20, 1 << 30
MAX_CATALOG = 10 << 20
COMMAND = f"python3 {sys.argv[0]}"
#: bytes, seconds, bits, highest rate
SOUND = (10 << 20, 5, (16,), 48000)
RECORDING = (100 << 20, 300, (16, 24), 96000)
PREVIEW = (10 << 20, 15, (16, 24), 96000)
#: bytes, pixels
IMAGE = (1 << 20, 2_000_000)


class Invalid(Exception):
    """The file can't be read safely, or at all."""


# ---- the part of JSON Schema that the two schemas use

def _is(value: Any, kind: str) -> bool:
    if isinstance(value, bool):
        return kind == "boolean"
    return isinstance(value, {"object": dict, "array": list, "string": str, "number": (int, float), "integer": int,
                              "boolean": bool}[kind])


def _matches(pattern: str, value: str) -> bool:
    # In JSON Schema "$" is the end. In Python it also fits before a last line break.
    return re.search(pattern.replace("$", r"\Z"), value, re.ASCII) is not None


def problems(value: Any, schema: dict[str, Any], at: str = "voice.json") -> list[str]:
    if "$ref" in schema:
        return problems(value, DEFS[schema["$ref"].rsplit("/", 1)[1]], at)
    if "type" in schema and not _is(value, schema["type"]):
        return [f"{at}: must be of type {schema['type']}"]
    out: list[str] = []
    if "const" in schema and value != schema["const"]:
        out.append(f"{at}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{at}: must be one of {', '.join(schema['enum'])}")
    if "anyOf" in schema and all(problems(value, s, at) for s in schema["anyOf"]):
        need = [r for s in schema["anyOf"] for r in s.get("required", [])]
        out.append(f"{at}: needs {' or '.join(need)}" if need else f"{at}: {value!r} is not allowed")
    if isinstance(value, str):
        if not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", len(value)):
            out.append(f"{at}: is empty or too long")
        elif "pattern" in schema and not _matches(schema["pattern"], value):
            out.append(f"{at}: {value[:80]!r} is not allowed")
    if _is(value, "number"):
        low = value > schema["exclusiveMinimum"] if "exclusiveMinimum" in schema else value >= schema.get("minimum", value)
        if not low or not value <= schema.get("maximum", value):
            out.append(f"{at}: {value} is out of range")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            out.append(f"{at}: must not be empty")
        if len(value) > schema.get("maxItems", len(value)):
            return [f"{at}: more than {schema['maxItems']} entries"]
        for i, item in enumerate(value):
            out += problems(item, schema.get("items", {}), f"{at}[{i}]")
    if isinstance(value, dict):
        out += [f"{at}: {name} is missing" for name in schema.get("required", []) if name not in value]
        for name, needs in schema.get("dependentRequired", {}).items():
            out += [f"{at}: {name} needs {n}" for n in needs if name in value and n not in value]
        for name, item in value.items():
            rule = schema.get("properties", {}).get(name, schema.get("additionalProperties"))
            if isinstance(rule, dict):
                out += problems(item, rule, f"{at}.{name}")
    return out


# ---- the container

def path_ok(name: str) -> bool:
    return not problems(name, DEFS["path"])


def _limit(name: str) -> int:
    return MAX_JSON if name in ("voice.json", "avatar.json", "recipe.json", "mimetype") else MAX_ALL


def read_zip(path: Path, mimetype: bytes = MIMETYPE) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    left = MAX_ALL
    try:
        with zipfile.ZipFile(path) as z:
            entries = z.infolist()
            if len(entries) > MAX_ENTRIES:
                raise Invalid(f"more than {MAX_ENTRIES} entries")
            first = entries[0] if entries else None
            if first is None or first.filename != "mimetype" or first.compress_type != zipfile.ZIP_STORED:
                raise Invalid("mimetype must be the first entry, and not compressed")
            for e in entries:
                name = e.filename
                if not path_ok(name[:-1] if e.is_dir() else name):
                    raise Invalid(f"path not allowed: {name[:80]!r}")
                if e.is_dir():
                    continue
                if name in files:
                    raise Invalid(f"in there twice: {name}")
                if e.flag_bits & 1 or stat.S_ISLNK(e.external_attr >> 16):
                    raise Invalid(f"encrypted, or a link: {name}")
                if e.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise Invalid(f"compression not allowed: {name}")
                limit = min(left, _limit(name))
                with z.open(e) as fh:
                    data = fh.read(limit + 1)  # what is really there, not what the archive claims
                if len(data) > limit:
                    raise Invalid(f"too big: {name}")
                left -= len(data)
                files[name] = data
    except (OSError, zipfile.BadZipFile, zlib.error, NotImplementedError, RuntimeError, EOFError, ValueError) as e:
        raise Invalid(f"not a readable zip archive: {e}") from e
    if files["mimetype"] != mimetype:
        raise Invalid(f"mimetype must be exactly {mimetype.decode()}")
    return files


def read_folder(path: Path, mimetype: bytes = MIMETYPE) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    left = MAX_ALL
    for p in sorted(path.rglob("*")):
        name = p.relative_to(path).as_posix()
        if p.is_symlink():
            raise Invalid(f"a link: {name}")
        if p.is_dir() or any(part.startswith(".") for part in p.relative_to(path).parts):
            continue
        if not path_ok(name):
            raise Invalid(f"path not allowed: {name[:80]!r}")
        size = p.stat().st_size
        if size > min(left, _limit(name)) or len(files) >= MAX_ENTRIES:
            raise Invalid(f"too big, or too many files: {name}")
        left -= size
        files[name] = p.read_bytes()
    if files.get("mimetype", mimetype) != mimetype:
        raise Invalid(f"mimetype must be exactly {mimetype.decode()}")
    return files


# ---- the check

def _audio(name: str, data: bytes, limits: tuple[int, int, tuple[int, ...], int]) -> list[str]:
    size, seconds, bits, top = limits
    if len(data) > size:
        return [f"{name}: too big"]
    if data[:4] == b"fLaC":
        return [] if name.lower().endswith(".flac") else [f"{name}: is FLAC, but isn't called .flac"]
    try:
        with wave.open(io.BytesIO(data)) as w:
            rate, frames = w.getframerate(), w.getnframes()
            real = len(w.readframes(frames)) // (w.getsampwidth() * w.getnchannels())
            if w.getsampwidth() * 8 not in bits or w.getnchannels() != 1 or not 16000 <= rate <= top:
                return [f"{name}: must be {' or '.join(map(str, bits))} bit, mono, 16 to {top // 1000} kHz"]
    except (wave.Error, EOFError, ZeroDivisionError):
        return [f"{name}: not a PCM WAV or FLAC file"]
    if real != frames or not 0 < frames <= seconds * rate:
        return [f"{name}: is empty, cut off, or longer than {seconds} seconds"]
    return []


def _image(name: str, data: bytes) -> list[str]:
    """Looks at the header only. Nothing is decoded."""
    size, pixels = IMAGE
    if len(data) > size:
        return [f"{name}: too big"]
    if data[:16] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" or len(data) < 33:
        return [f"{name}: not a PNG file"]
    width, height = struct.unpack(">II", data[16:24])
    return [] if 0 < width * height <= pixels else [f"{name}: must have 1 to {pixels} pixels"]


def _json(data: bytes, name: str) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as e:
        raise Invalid(f"{name} can't be read: {e}") from e


def load(path: Path) -> tuple[dict[str, bytes], Any]:
    files = read_folder(path) if path.is_dir() else read_zip(path)
    if "voice.json" not in files:
        raise Invalid("voice.json is missing")
    return files, _json(files["voice.json"], "voice.json")


def check(path: Path) -> tuple[list[str], list[str]]:
    """What is wrong, and what is only worth knowing."""
    try:
        if path.suffix == ".json":
            return check_catalog(path)
        files, voice = load(path)
    except Invalid as e:
        return [str(e)], []
    wrong = problems(voice, SCHEMA)
    if wrong:
        return wrong, []
    notes: list[str] = []
    named = {"voice.json", "mimetype"}
    for s in voice.get("speech", []):
        if "file" in s:
            named.add(s["file"])
            if s["file"] not in files:
                wrong.append(f"{s['file']}: is missing")
                continue
            if "sha256" not in s["model"]:
                notes.append(f"{s['file']}: better with the sha256 of the model it works with")
            if "sha256" in s and hashlib.sha256(files[s["file"]]).hexdigest() != s["sha256"]:
                wrong.append(f"{s['file']}: isn't the file sha256 stands for")
    sources = voice.get("sources", {})
    sounds = voice.get("sounds", [])
    audio = [(s["file"], RECORDING) for s in voice["references"]]
    audio += [(s["file"], SOUND) for s in sounds] + [(s["original"], RECORDING) for s in sounds if "original" in s]
    preview = voice.get("preview")
    if preview is None:
        notes.append("better with a preview, so that people can listen before they choose")
    else:
        audio.append((preview["audio"], PREVIEW))
        if "image" in preview:
            named.add(preview["image"])
            wrong += _image(preview["image"], files[preview["image"]]) if preview["image"] in files else [
                f"{preview['image']}: is missing"]
    for name, limits in audio:
        named.add(name)
        wrong += _audio(name, files[name], limits) if name in files else [f"{name}: is missing"]
    for s in [*voice["references"], *sounds]:
        if "source" not in s:
            notes.append(f"{s['file']}: names no source")
        elif s["source"] not in sources:
            wrong.append(f"{s['file']}: source {s['source']!r} isn't in sources")
    notes += [f"{name}: not named in voice.json, players ignore it" for name in sorted(files.keys() - named)]
    return wrong, notes


def check_catalog(path: Path) -> tuple[list[str], list[str]]:
    """Voice files with a relative address are looked at, too. Nothing is fetched."""
    try:
        with path.open("rb") as fh:
            data = fh.read(MAX_CATALOG + 1)
    except OSError as e:
        raise Invalid(f"can't be read: {e.strerror}") from e
    found = read_catalog(data)
    wrong: list[str] = []
    notes: list[str] = []
    elsewhere = 0
    for v in found["voices"]:
        what = f"{v['id']} {v['version']}"
        preview = v.get("preview", {})
        for address in [v.get("file"), preview.get("audio"), preview.get("image")]:
            if address is None:
                continue
            if address.startswith("https://"):
                elsewhere += 1
                continue
            there = path.parent / unquote(address)
            if not there.is_file():
                wrong.append(f"{what}: {address} isn't there")
            elif address == v.get("file"):
                wrong += [f"{what}: {x}" for x in _not_as_listed(there, v)]
        if "withdrawn" not in v and not preview:
            notes.append(f"{what}: has no preview, so nobody can listen before they choose")
    if elsewhere:
        notes.append(f"{elsewhere} files are somewhere else and were not looked at")
    return wrong, notes


# ---- making

def pack(folder: Path, out: Path) -> list[str]:
    """Writes the voice file, with a picture of the preview if there is none. Returns notes."""
    wrong, _ = check(folder)
    if wrong:
        raise Invalid("\n".join(wrong))
    files, voice = load(folder)
    notes = []
    preview = voice.get("preview")
    if preview is None:
        notes.append("there is no preview. With one, people can listen before they choose: see 'Preview' in the standard")
    elif "image" not in preview:
        if files[preview["audio"]][:4] == b"fLaC":
            notes.append("no picture was drawn, that only works with a WAV preview")
        else:
            name = str(Path(preview["audio"]).with_suffix(".png").as_posix())
            if name in files:
                raise Invalid(f"{name} is there, but voice.json doesn't name it. Add it as preview.image, or delete it")
            preview["image"] = name
            files[name] = picture.draw(files[preview["audio"]])
            files["voice.json"] = (json.dumps(voice, ensure_ascii=False, indent=2) + "\n").encode()
    parts = [x for key in ("references", "speech", "sounds") for x in voice.get(key, [])] + [preview or {}]
    named = [x[key] for x in parts for key in ("file", "original", "audio", "image") if key in x]
    with zipfile.ZipFile(out, "w") as z:
        for name in ["mimetype", "voice.json", *sorted(set(named))]:
            entry = zipfile.ZipInfo(name)  # a fixed date, so the same voice gives the same file
            entry.external_attr = 0o644 << 16
            entry.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            z.writestr(entry, MIMETYPE if name == "mimetype" else files[name])
    return notes


#: what a voice file says that people choose by
COPIED = ("id", "version", "name", "languages", "license", "description", "gender", "pitch", "tags")


def make_catalog(folder: Path, out: Path, title: str | None = None, files_at: str | None = None) -> list[str]:
    """Everything comes out of the voice files. What people wrote into the catalog stays. Returns notes."""
    paths = sorted(folder.glob("*.aivox"))
    if not paths:
        raise Invalid(f"there are no .aivox files in {folder}")
    if files_at and not files_at.startswith("https://"):
        raise Invalid("--files-at must start with https://")
    old = read_catalog(out.read_bytes()) if out.exists() else {"aivox_catalog": VERSION, "title": "Voices", "voices": []}
    voices = {(v["id"], v["version"]): v for v in old["voices"]}
    new: set[tuple[str, str]] = set()
    write: dict[Path, bytes] = {}
    for path in paths:
        wrong, _ = check(path)
        if wrong:
            raise Invalid("\n".join(f"{path.name}: {x}" for x in wrong))
        files, voice = load(path)
        data = path.read_bytes()
        key = (voice["id"], voice["version"])
        if key in new:
            raise Invalid(f"{path.name}: {key[0]} {key[1]} is in the folder twice")
        entry = {k: voice[k] for k in COPIED if k in voice}
        engines = sorted({s["engine"] for s in voice.get("speech", [])})
        if engines:
            entry["engines"] = engines
        if "preview" in voice:
            entry["preview"] = {"transcript": voice["preview"]["transcript"]}
            for part in ("audio", "image"):
                if part in voice["preview"]:
                    name = voice["preview"][part]
                    kind = ".png" if part == "image" else ".flac" if files[name][:4] == b"fLaC" else ".wav"
                    entry["preview"][part] = "previews/" + quote(path.stem + kind)
                    write[out.parent / "previews" / (path.stem + kind)] = files[name]
        if files_at:
            address = files_at.rstrip("/") + "/" + quote(path.name)
        else:
            address = quote(Path(os.path.relpath(path, out.parent)).as_posix())
            if address.startswith("../"):
                raise Invalid(f"{path.name} isn't below the catalog. Say where it will be on the web: --files-at https://...")
        entry.update(aivox=voice["aivox"], file=address, size=len(data), sha256=hashlib.sha256(data).hexdigest())
        before = voices.get(key, {})
        if before.get("sha256", entry["sha256"]) != entry["sha256"]:
            raise Invalid(f"{path.name}: version {key[1]} is in the catalog with other content. Raise the version in "
                          f"voice.json. If nobody has the old file yet, take its entry out of {out.name} instead")
        entry.update({k: v for k, v in before.items() if k == "withdrawn" or k.startswith("x-")})
        voices[key] = entry
        new.add(key)
    if title:
        old["title"] = title
    old["voices"] = [voices[k] for k in sorted(voices, key=lambda k: (k[0], _order(k[1])))]
    text = (json.dumps(old, ensure_ascii=False, indent=2) + "\n").encode()
    read_catalog(text)
    out.parent.mkdir(parents=True, exist_ok=True)
    for path, data in write.items():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    out.write_bytes(text)
    return [f"{k[0]} {k[1]} stays in the catalog, though its file isn't in the folder" for k in voices if k not in new]


# ---- getting

def read_catalog(data: bytes) -> dict[str, Any]:
    if len(data) > MAX_CATALOG:
        raise Invalid("this catalog is too big")
    found = _json(data, "the catalog")
    if isinstance(found, dict) and "aivox_catalog" not in found:
        raise Invalid("this is no aivox catalog")
    wrong = problems(found, CATALOG, "catalog")
    if wrong:
        raise Invalid("\n".join(wrong[:20]))
    seen: set[tuple[str, str]] = set()
    for v in found["voices"]:
        if (v["id"], v["version"]) in seen:
            raise Invalid(f"{v['id']} {v['version']} is in the catalog twice")
        seen.add((v["id"], v["version"]))
    return found


def _order(version: str) -> tuple[Any, ...]:
    """To sort by semantic version."""
    core, _, pre = version.partition("+")[0].partition("-")
    parts = [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in pre.split(".")] if pre else []
    return [int(x) for x in core.split(".")], not pre, parts


def _sha256(fh: BinaryIO) -> str:
    h = hashlib.sha256()
    while data := fh.read(1 << 20):
        h.update(data)
    return h.hexdigest()


def _not_as_listed(path: Path, entry: dict[str, Any]) -> list[str]:
    """The size and the sha256 come first. Only then is the file opened."""
    with path.open("rb") as fh:
        size = os.fstat(fh.fileno()).st_size
        if size != entry["size"] or _sha256(fh) != entry["sha256"]:
            return ["the file isn't the one the catalog lists"]
    wrong, _ = check(path)
    if wrong:
        return wrong
    voice = load(path)[1]
    return [] if (voice["id"], voice["version"]) == (entry["id"], entry["version"]) else [
        "the file holds another voice than the catalog says"]


def _https(address: str) -> str:
    try:
        parts = urlsplit(address)
        fine = parts.scheme == "https" and parts.hostname and "@" not in parts.netloc
    except ValueError:
        fine = False
    if not fine:
        raise Invalid(f"{address[:200]!r} is not an https address")
    return address


class _OnlyHttps(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        return super().redirect_request(req, fp, code, msg, headers, _https(newurl))


def _download(address: str, limit: int, out: BinaryIO) -> str:
    """Never takes more than limit. Returns the address it came from in the end."""
    try:
        request = urllib.request.Request(_https(address), headers={"User-Agent": "aivox"})
        with urllib.request.build_opener(_OnlyHttps).open(request, timeout=30) as answer:
            while data := answer.read(min(1 << 16, limit + 1)):
                limit -= len(data)
                if limit < 0:
                    raise Invalid(f"{address} is bigger than it should be")
                out.write(data)
            return answer.geturl()
    except urllib.error.HTTPError as e:
        raise Invalid(f"{address} can't be fetched: the server says {e.code}. Is the address right?") from e
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Invalid(f"{address} can't be fetched: {getattr(e, 'reason', e)}") from e


def _plain(text: str) -> str:
    """For a terminal: text from a stranger must not control it."""
    return "".join(c if c.isprintable() else " " for c in text)


def get(address: str, out: Path | None = None) -> None:
    address, wanted = urldefrag(address)
    wanted, _, version = unquote(wanted).partition("@")
    buffer = io.BytesIO()
    base = _download(address, MAX_CATALOG, buffer)
    found = read_catalog(buffer.getvalue())
    if not wanted:
        for v in found["voices"]:
            if "withdrawn" not in v:
                words = [", ".join(v["languages"]), v.get("gender"), *v.get("tags", [])]
                print(_plain(f"{v['name']} {v['version']} ({', '.join(filter(None, words))})"))
                print(f"    {COMMAND} get '{address}#{v['id']}'")
        return
    same = [v for v in found["voices"] if v["id"] == wanted]
    if not same:
        raise Invalid(f"there is no voice {wanted!r} in this catalog. To see what there is: "
                      f"{COMMAND} get '{address}'")
    if version:
        same = [v for v in same if v["version"] == version]
        if not same:
            raise Invalid(f"there is no version {version!r} of this voice. Leave out the '@...' to get the newest")
    good = [v for v in same if "withdrawn" not in v]
    if not good:
        raise Invalid(_plain(f"this voice was withdrawn: {same[-1]['withdrawn']}"))
    fits = [v for v in good if v["aivox"] == VERSION]
    if not fits:
        raise Invalid(f"this voice follows aivox {good[-1]['aivox']}, and this tool knows only {VERSION}. "
                      "Get the newest version of the tool")
    entry = max(fits, key=lambda v: ("-" not in v["version"].partition("+")[0], _order(v["version"])))
    out = out or Path(wanted.rpartition(".")[2] + ".aivox")
    if out.exists():
        raise Invalid(f"{out} is already there. Move it away, or give another name: --out other.aivox")
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".aivox-") as tmp:
        part = Path(tmp) / "part.aivox"
        with part.open("wb") as fh:
            _download(urljoin(base, entry["file"]), entry["size"], fh)
        wrong = _not_as_listed(part, entry)
        if wrong:
            raise Invalid("\n".join(["the file was not kept:", *wrong]))
        voice = load(part)[1]
        part.replace(out)
    print(_plain(f"{voice['name']} is in {out} (licence: {voice['license']})"))
    if "person" in voice:
        print(_plain(f"This is the voice of a real person, {voice['person']['name']}: {voice['person']['consent']}"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True, metavar="get | check | pack | catalog")
    p = sub.add_parser("get", help="list the voices of a catalog, or get one")
    p.add_argument("address", help="https address of a catalog, and #id for one voice (#id@1.0.0 for one version)")
    p.add_argument("--out", type=Path, help="name of the file (default: the end of the id)")
    sub.add_parser("check", help="is it valid?").add_argument("path", type=Path)
    p = sub.add_parser("pack", help="make a voice file out of a folder")
    p.add_argument("folder", type=Path)
    p.add_argument("out", type=Path, nargs="?", help="default: the folder's name with .aivox")
    p = sub.add_parser("catalog", help="make a catalog out of a folder of voice files")
    p.add_argument("folder", type=Path)
    p.add_argument("--out", type=Path, help="default: catalog.json in the folder")
    p.add_argument("--title", help="what people see (default: what is in the catalog already)")
    p.add_argument("--files-at", metavar="ADDRESS", help="https address of the voice files, if they aren't with the catalog")
    a = ap.parse_args(argv)
    try:
        if a.do == "get":
            get(a.address, a.out)
            return 0
        if a.do in ("pack", "catalog"):
            if not a.folder.is_dir():
                raise Invalid(f"{a.folder} is not a folder")
            if a.do == "pack":
                folder = a.folder.resolve()
                out = a.out or folder.with_name(folder.name + ".aivox")
                notes = pack(a.folder, out)
            else:
                out = a.out or a.folder / "catalog.json"
                notes = make_catalog(a.folder, out, a.title, a.files_at)
            for line in notes:
                print("note:", line)
            print(f"wrote {out}")
            return 0
    except (Invalid, OSError) as e:
        for line in str(e).splitlines():
            print(_plain(line), file=sys.stderr)
        return 1
    wrong, notes = check(a.path)
    for line in notes:
        print("note:", _plain(line))
    for line in wrong:
        print("wrong:", _plain(line))
    print("not valid" if wrong else "valid")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
