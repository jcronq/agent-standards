from __future__ import annotations

import contextlib
import io
import json
import math
import re
import struct
import sys
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import aivox  # noqa: E402
import picture  # noqa: E402

EXAMPLE = ROOT / "aivox/example"


def wav(seconds: float = .1, rate: int = 24000, channels: int = 1) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(2 * channels * int(seconds * rate)))
    return out.getvalue()


class Aivox(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.voice = json.loads((EXAMPLE / "voice.json").read_text("utf-8"))
        parts = [*self.voice["references"], *self.voice["sounds"]]
        self.files = {s["file"]: (EXAMPLE / s["file"]).read_bytes() for s in parts}
        self.files["preview/hello.wav"] = wav()

    def wrong(self, *extra: tuple[str, bytes], mimetype: bytes = aivox.MIMETYPE, first: bool = True) -> list[str]:
        path = self.dir / "t.aivox"
        rest = [("voice.json", json.dumps(self.voice).encode()), *self.files.items(), *extra]
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            if first:
                z.writestr("mimetype", mimetype, zipfile.ZIP_STORED)
            for name, data in rest:
                z.writestr(name, data)
        return aivox.check(path)[0]

    def test_example_is_valid_as_folder_and_packed(self) -> None:
        self.assertEqual(aivox.check(EXAMPLE), ([], []))
        a, b = self.dir / "a.aivox", self.dir / "b.aivox"
        aivox.pack(EXAMPLE, a)
        aivox.pack(EXAMPLE, b)
        self.assertEqual(aivox.check(a), ([], []))
        self.assertEqual(a.read_bytes(), b.read_bytes())
        self.assertEqual(a.read_bytes()[30:61], b"mimetype" + aivox.MIMETYPE)

    def test_json_in_the_text_is_valid(self) -> None:
        text = (ROOT / "aivox/README.md").read_text("utf-8")
        voice = json.loads(re.search(r"```json\n(\{.*?\n\})\n```", text, re.S)[1])
        person = json.loads("{" + re.search(r'```json\n("person".*?)\n```', text, re.S)[1] + "}")
        self.assertEqual(aivox.problems({**voice, **person}, aivox.SCHEMA), [])

    def test_kinds_are_the_same_in_text_and_schema(self) -> None:
        text = (ROOT / "aivox/README.md").read_text("utf-8").split("**Kinds**")[1].split("Own kinds")[0]
        kinds = aivox.SCHEMA["properties"]["sounds"]["items"]["properties"]["kind"]["anyOf"][0]["enum"]
        self.assertEqual(re.findall(r"^\| `(.+?)`", text, re.M), kinds)

    def test_container(self) -> None:
        self.assertEqual(self.wrong(), [])
        self.assertTrue(self.wrong(first=False))
        self.assertTrue(self.wrong(mimetype=aivox.MIMETYPE + b"\n"))
        self.assertTrue(self.wrong(("sounds/../../x", b"")))
        for name in ("/x", "a//b", "./a", "a/..", "a\\b", "c:x", "..", "", "a\n"):
            self.assertFalse(aivox.path_ok(name), name)
        for name in ("a", "sounds/mm-hm-1.wav", ".hidden", "a..b/c"):
            self.assertTrue(aivox.path_ok(name), name)

    def test_too_big_is_refused_whatever_the_archive_says(self) -> None:
        self.voice["x-big"] = "a" * (aivox.MAX_JSON + 1)
        self.assertIn("too big: voice.json", self.wrong())

    def test_not_a_zip(self) -> None:
        path = self.dir / "t.aivox"
        path.write_bytes(b"hello")
        self.assertTrue(aivox.check(path)[0])

    def test_a_link_in_a_folder_is_refused(self) -> None:
        (self.dir / "voice.json").symlink_to(EXAMPLE / "voice.json")
        self.assertTrue(aivox.check(self.dir)[0])

    def test_manifest(self) -> None:
        def with_(**change: object) -> list[str]:
            return aivox.problems({**self.voice, **change}, aivox.SCHEMA)

        self.assertEqual(with_(**{"x-own": 1, "unknown": 2}), [])
        self.assertTrue(with_(aivox="0.3"))
        self.assertTrue(with_(gender="loud"))
        self.assertTrue(with_(tags=["a"] * 11))
        self.assertTrue(with_(preview={"audio": "a.wav"}))
        self.assertTrue(with_(references=[]))
        self.assertTrue(with_(references=[{"file": "a.wav", "language": "en"}]))
        self.assertEqual(with_(speech=[]), [])
        entry = {"engine": "kokoro", "model": {"name": "Kokoro-82M", "version": "1.0"}}
        self.assertEqual(with_(speech=[entry]), [])
        self.assertTrue(with_(speech=[{"engine": "kokoro"}]))
        self.assertTrue(with_(speech=[{**entry, "model": "kokoro"}]))
        self.assertTrue(with_(speech=[{**entry, "model": {"name": "Kokoro-82M"}}]))
        self.assertTrue(with_(speech=[{**entry, "speed": 0}]))
        self.assertTrue(with_(speech=[{**entry, "speed": True}]))
        self.assertTrue(with_(speech=[{**entry, "sha256": "0" * 64}]))
        self.assertTrue(with_(pronunciations=[{"text": "GIF"}]))
        self.assertTrue(with_(person={"name": "Sam Example"}))
        self.assertTrue(with_(sounds=[{"file": "a.wav", "kind": "burp"}]))
        self.assertEqual(with_(sounds=[{"file": "a.wav", "kind": "x-burp"}]), [])
        for name in self.voice:
            missing = {k: v for k, v in self.voice.items() if k != name}
            self.assertEqual(bool(aivox.problems(missing, aivox.SCHEMA)), name in aivox.SCHEMA["required"], name)

    def test_sounds(self) -> None:
        first = self.voice["sounds"][0]["file"]
        for bad in (b"RIFF", wav(6), wav(rate=8000), wav(channels=2), wav(0), wav()[:-10]):
            self.files[first] = bad
            self.assertEqual(len(self.wrong()), 1, bad[:20])
        del self.files[first]
        self.assertEqual(self.wrong(), [f"{first}: is missing"])

    def test_source_has_to_be_there(self) -> None:
        self.voice["sources"] = {}
        self.assertEqual(len(self.wrong()), len(self.files) - 1)  # the preview names none

    def test_references_and_originals(self) -> None:
        first = self.voice["references"][0]["file"]
        self.files[first] = wav(6, rate=96000)
        self.assertEqual(self.wrong(), [])
        self.files[first] = wav(1, channels=2)
        self.assertEqual(len(self.wrong()), 1)
        self.files[first] = wav(1)
        self.voice["sounds"][0]["original"] = "originals/a.wav"
        self.assertEqual(self.wrong(), ["originals/a.wav: is missing"])
        self.assertEqual(self.wrong(("originals/a.wav", wav(6))), [])

    def test_sha256(self) -> None:
        self.voice["speech"][0].update(file="speech/a.bin", sha256="0" * 64)
        self.assertEqual(len(self.wrong(("speech/a.bin", b"data"))), 1)

    def test_preview(self) -> None:
        self.files["preview/hello.wav"] = wav(16)
        self.assertEqual(len(self.wrong()), 1)
        self.files["preview/hello.wav"] = wav()
        self.voice["preview"]["image"] = "preview/a.png"
        self.assertEqual(self.wrong(), ["preview/a.png: is missing"])
        good = picture.draw(wav())
        self.assertEqual(self.wrong(("preview/a.png", good)), [])

        def sized(width: int, height: int) -> bytes:
            return good[:16] + struct.pack(">II", width, height) + good[24:]

        for bad in (b"", good[:20], b"GIF89a" + good, sized(0, 10), sized(50000, 50000), good + bytes(1 << 20)):
            self.assertEqual(len(self.wrong(("preview/a.png", bad))), 1, bad[:30])

    def test_pack_draws_the_picture(self) -> None:
        out = self.dir / "a.aivox"
        self.assertEqual(aivox.pack(EXAMPLE, out), [])
        files, voice = aivox.load(out)
        self.assertEqual(voice["preview"]["image"], "preview/hello.png")
        self.assertEqual(files["preview/hello.png"], picture.draw(files["preview/hello.wav"]))


class Picture(unittest.TestCase):
    def tone(self, hz: float, rate: int, width: int = 2) -> bytes:
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(width)
            w.setframerate(rate)
            top = (1 << (8 * width - 1)) - 1
            w.writeframes(b"".join(
                round(top * sum(math.sin(2 * math.pi * hz * k * i / rate) for k in (1, 2, 3)) / 4)
                .to_bytes(width, "little", signed=True) for i in range(rate // 2)))
        return out.getvalue()

    def test_melody_and_scale_are_the_same_at_any_rate(self) -> None:
        for hz, rate, width in ((110, 16000, 2), (220, 24000, 2), (220, 48000, 3), (400, 44100, 2)):
            loud, pitch = picture.analyse(self.tone(hz, rate, width))
            self.assertEqual(len(loud), 40)
            self.assertAlmostEqual(pitch[20] / hz, 1, delta=.02)
            top = max(range(picture.HEIGHT), key=lambda r: loud[20][r])
            at = picture.LOW * 2 ** (picture.OCTAVES * (top + .5) / picture.HEIGHT)
            self.assertLess(min(abs(at / hz / k - 1) for k in (1, 2, 3)), .08)
            self.assertAlmostEqual(max(loud[20]), -12, delta=4)  # a quarter of the highest value

    def test_png(self) -> None:
        for sound in (wav(0.01), wav(9), wav(1)):
            png = picture.draw(sound)
            self.assertEqual(aivox._image("a.png", png), [])
            self.assertEqual(struct.unpack(">II", png[16:24]), (picture.WIDTH, picture.HEIGHT))


HOME = "https://voices.example/"


class Catalog(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.web: dict[str, bytes] = {}
        (self.dir / "a").mkdir()

    def add(self, version: str = "1.0.0", folder: str = "a", **change: object) -> Path:
        path = self.dir / folder / f"sample-{version}.aivox"
        voice = {**json.loads((EXAMPLE / "voice.json").read_text("utf-8")), "version": version, **change}
        named = [voice["preview"]["audio"], *(x["file"] for k in ("references", "sounds") for x in voice[k])]
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("mimetype", aivox.MIMETYPE)
            z.writestr("voice.json", json.dumps(voice))
            for name in named:
                z.write(EXAMPLE / name, name)
        return path

    def make(self, **how: object) -> dict:
        out = self.dir / "a/catalog.json"
        aivox.make_catalog(self.dir / "a", out, **how)
        found = json.loads(out.read_text("utf-8"))
        self.web = {HOME + p.relative_to(self.dir / "a").as_posix(): p.read_bytes()
                    for p in (self.dir / "a").rglob("*") if p.is_file()}
        return found

    def edit(self, **change: object) -> None:
        found = json.loads(self.web[HOME + "catalog.json"])
        found["voices"][-1].update(change)
        self.web[HOME + "catalog.json"] = json.dumps(found).encode()

    def get(self, address: str, out: str = "got.aivox") -> str:
        def answer(request: object, timeout: float) -> object:
            if request.full_url not in self.web:
                raise OSError("not there")
            reply = io.BytesIO(self.web[request.full_url])
            reply.geturl = lambda: request.full_url
            return reply

        said = io.StringIO()
        with mock.patch.object(aivox.urllib.request, "build_opener", lambda *_: mock.Mock(open=answer)), \
                contextlib.redirect_stdout(said):
            aivox.get(address, self.dir / out)
        return said.getvalue()

    def refused(self, address: str, why: str) -> None:
        with self.assertRaisesRegex(aivox.Invalid, why):
            self.get(address)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a"])

    def test_json_in_the_text_is_valid(self) -> None:
        text = (ROOT / "aivox/catalog.md").read_text("utf-8")
        whole, withdrawn = (json.loads(x) for x in re.findall(r"```json\n(.*?)\n```", text, re.S))
        aivox.read_catalog(json.dumps(whole).encode())
        aivox.read_catalog(json.dumps({**whole, "voices": [withdrawn]}).encode())
        for name in aivox.CATALOG["properties"]["voices"]["items"]["properties"]:
            self.assertIn(f"`{name}`", text)

    def test_make_and_check(self) -> None:
        self.add()
        self.add("1.10.0")
        self.add("1.9.0")
        found = self.make(title="Mine")
        self.assertEqual([v["version"] for v in found["voices"]], ["1.0.0", "1.9.0", "1.10.0"])
        self.assertEqual(found["voices"][0]["preview"]["audio"], "previews/sample-1.0.0.wav")
        path = self.dir / "a/catalog.json"
        self.assertEqual(aivox.check(path), ([], []))
        (self.dir / "a/sample-1.9.0.aivox").write_bytes(b"other")
        self.assertEqual(aivox.check(path)[0], ["org.example.sample 1.9.0: the file isn't the one the catalog lists"])
        (self.dir / "a/previews/sample-1.0.0.wav").unlink()
        self.assertEqual(len(aivox.check(path)[0]), 2)

    def test_making_it_again_keeps_what_people_wrote(self) -> None:
        self.add()
        path = self.dir / "a/catalog.json"
        found = self.make(title="Mine", files_at="https://files.example/v1")
        self.assertEqual(found["voices"][0]["file"], "https://files.example/v1/sample-1.0.0.aivox")
        found["voices"][0]["withdrawn"] = "A mistake."
        path.write_text(json.dumps(found))
        self.add("1.0.1")
        found = self.make()
        self.assertEqual((found["title"], found["voices"][0]["withdrawn"]), ("Mine", "A mistake."))
        self.add("1.0.1", description="Something else")
        with self.assertRaisesRegex(aivox.Invalid, "Raise the version"):
            self.make()
        (self.dir / "a/sample-1.0.1.aivox").unlink()
        self.assertEqual(len(self.make()["voices"]), 2)

    def test_rules(self) -> None:
        self.add()
        good = self.make()

        def wrong(**change: object) -> bool:
            try:
                aivox.read_catalog(json.dumps({**good, "voices": [{**good["voices"][0], **change}]}).encode())
            except aivox.Invalid:
                return True
            return False

        self.assertFalse(wrong(unknown=1, aivox="7.0"))
        for file in ("a.aivox", "/a/b.aivox", "../b.aivox", "https://x.example/a.aivox", "https://x.example"):
            self.assertFalse(wrong(file=file), file)
        for file in ("", "http://x.example/a", "//x.example/a", "file:///etc/passwd", "javascript:alert(1)", "a b",
                     "https://me:pw@x.example/a", "https:///a", "a\\b", "data:,x"):
            self.assertTrue(wrong(file=file), file)
        self.assertTrue(wrong(size=0))
        self.assertTrue(wrong(size=True))
        self.assertTrue(wrong(size=1.5))
        self.assertTrue(wrong(sha256="0"))
        self.assertTrue(wrong(id="Sample"))
        for bad in (b"", b"[]", b"{}", json.dumps({**good, "voices": good["voices"] * 2}).encode()):
            self.assertRaises(aivox.Invalid, aivox.read_catalog, bad)

    def test_get(self) -> None:
        for version in ("1.9.0", "1.10.0", "2.0.0-beta.2"):
            self.add(version)
        self.make()
        address = HOME + "catalog.json"
        self.assertIn(address + "#org.example.sample", self.get(address))
        self.get(address + "#org.example.sample")
        self.assertEqual(aivox.load(self.dir / "got.aivox")[1]["version"], "1.10.0")
        with self.assertRaisesRegex(aivox.Invalid, "already there"):
            self.get(address + "#org.example.sample")
        self.get(address + "#org.example.sample@2.0.0-beta.2", "beta.aivox")
        self.assertEqual(aivox.load(self.dir / "beta.aivox")[1]["version"], "2.0.0-beta.2")

    def test_get_refuses(self) -> None:
        path = self.add()
        self.make()
        voice = HOME + "catalog.json#org.example.sample"
        file = HOME + path.name
        self.refused("http://voices.example/catalog.json", "not an https address")
        self.refused("file:///etc/passwd", "not an https address")
        self.refused(HOME + "other.json", "can't be fetched")
        self.refused(HOME + "catalog.json#org.example.other", "no voice")
        self.refused(voice + "@3.0.0", "no version")
        data = self.web[file]
        self.web[file] = data + b"x"
        self.refused(voice, "bigger")
        self.web[file] = data[:-1]
        self.refused(voice, "isn't the one")
        self.web[file] = data[:-1] + bytes([data[-1] ^ 1])
        self.refused(voice, "isn't the one")
        self.web[file] = data
        self.edit(version="1.0.1")
        self.refused(voice, "another voice")
        self.edit(aivox="9.0")
        self.refused(voice, "newest version of the tool")
        self.edit(withdrawn="Gone.\x1b[2J")
        self.refused(voice, r"withdrawn: Gone\. \[2J")
        self.assertNotIn("sample", self.get(HOME + "catalog.json"))

    def test_a_file_that_breaks_the_rules_is_not_kept(self) -> None:
        path = self.add()
        self.make()
        bad = b"not a zip"
        self.web[HOME + path.name] = bad
        self.edit(size=len(bad), sha256=aivox.hashlib.sha256(bad).hexdigest())
        self.refused(HOME + "catalog.json#org.example.sample", "not a readable zip")

    def test_redirects_stay_on_https(self) -> None:
        handler = aivox._OnlyHttps()
        request = aivox.urllib.request.Request(HOME)
        self.assertTrue(handler.redirect_request(request, None, 302, "", {}, "https://b.example/"))
        with self.assertRaises(aivox.Invalid):
            handler.redirect_request(request, None, 302, "", {}, "http://b.example/")


if __name__ == "__main__":
    unittest.main()
