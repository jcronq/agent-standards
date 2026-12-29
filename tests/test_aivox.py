from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import aivox  # noqa: E402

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
        self.assertTrue(with_(aivox="0.2"))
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
        self.assertEqual(len(self.wrong()), len(self.files))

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


if __name__ == "__main__":
    unittest.main()
