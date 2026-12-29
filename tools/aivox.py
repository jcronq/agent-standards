#!/usr/bin/env python3
"""Check and pack aivox voice files (aivox/README.md). Standard library only.

    python tools/aivox.py check <file.aivox or folder>
    python tools/aivox.py pack <folder> <file.aivox>
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import stat
import sys
import wave
import zipfile
import zlib
from pathlib import Path
from typing import Any

MIMETYPE = b"application/x-aivox+zip"
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "aivox/voice.schema.json").read_text("utf-8"))
MAX_ENTRIES, MAX_JSON, MAX_ALL = 1000, 1 << 20, 1 << 30
#: bytes, seconds, bits, highest rate
SOUND = (10 << 20, 5, (16,), 48000)
RECORDING = (100 << 20, 300, (16, 24), 96000)


class Invalid(Exception):
    """The file can't be read safely, or at all."""


# ---- the part of JSON Schema that voice.schema.json uses

def _is(value: Any, kind: str) -> bool:
    if kind in ("number", "boolean") and isinstance(value, bool):
        return kind == "boolean"
    return isinstance(value, {"object": dict, "array": list, "string": str, "number": (int, float), "boolean": bool}[kind])


def _matches(pattern: str, value: str) -> bool:
    # In JSON Schema "$" is the end. In Python it also fits before a last line break.
    return re.search(pattern.replace("$", r"\Z"), value, re.ASCII) is not None


def problems(value: Any, schema: dict[str, Any], at: str = "voice.json") -> list[str]:
    if "$ref" in schema:
        return problems(value, SCHEMA["$defs"][schema["$ref"].rsplit("/", 1)[1]], at)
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
    return not problems(name, SCHEMA["$defs"]["path"])


def _limit(name: str) -> int:
    return MAX_JSON if name in ("voice.json", "mimetype") else MAX_ALL


def read_zip(path: Path) -> dict[str, bytes]:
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
    if files["mimetype"] != MIMETYPE:
        raise Invalid(f"mimetype must be exactly {MIMETYPE.decode()}")
    return files


def read_folder(path: Path) -> dict[str, bytes]:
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
    if files.get("mimetype", MIMETYPE) != MIMETYPE:
        raise Invalid(f"mimetype must be exactly {MIMETYPE.decode()}")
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


def check(path: Path) -> tuple[list[str], list[str]]:
    """What is wrong, and what is only worth knowing."""
    try:
        files = read_folder(path) if path.is_dir() else read_zip(path)
        if "voice.json" not in files:
            raise Invalid("voice.json is missing")
        try:
            voice = json.loads(files["voice.json"].decode("utf-8"))
        except (ValueError, RecursionError) as e:
            raise Invalid(f"voice.json can't be read: {e}") from e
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


def pack(folder: Path, out: Path) -> None:
    wrong, _ = check(folder)
    if wrong:
        raise Invalid("\n".join(wrong))
    files = read_folder(folder)
    voice = json.loads(files["voice.json"])
    parts = [x for key in ("references", "speech", "sounds") for x in voice.get(key, [])]
    named = [x[key] for x in parts for key in ("file", "original") if key in x]
    with zipfile.ZipFile(out, "w") as z:
        for name in ["mimetype", "voice.json", *sorted(set(named))]:
            entry = zipfile.ZipInfo(name)  # a fixed date, so the same voice gives the same file
            entry.external_attr = 0o644 << 16
            entry.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            z.writestr(entry, MIMETYPE if name == "mimetype" else files[name])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="do", required=True)
    sub.add_parser("check").add_argument("path", type=Path)
    p = sub.add_parser("pack")
    p.add_argument("folder", type=Path)
    p.add_argument("out", type=Path)
    a = ap.parse_args(argv)
    if a.do == "pack":
        try:
            pack(a.folder, a.out)
        except Invalid as e:
            print(e, file=sys.stderr)
            return 1
        print(f"wrote {a.out}")
        return 0
    wrong, notes = check(a.path)
    for line in notes:
        print("note:", line)
    for line in wrong:
        print("wrong:", line)
    print("not valid" if wrong else "valid")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
