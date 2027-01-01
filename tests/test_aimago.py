from __future__ import annotations

import contextlib
import copy
import io
import json
import stat
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import aimago  # noqa: E402
import aivox  # noqa: E402
import make_example  # noqa: E402

EXAMPLE = ROOT / "aimago/example"
FILES, AVATAR, RECIPE = aimago.load(EXAMPLE)
PROMPT = "a small friendly robot"


def png_chunk(name: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def with_chunk(png: bytes, name: bytes, data: bytes) -> bytes:
    return png[:33] + png_chunk(name, data) + png[33:]


def empty_png(width: int, height: int) -> bytes:
    return (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0))
            + png_chunk(b"IDAT", zlib.compress(bytes((1 + -(-width // 8)) * height))) + png_chunk(b"IEND", b""))


class Aimago(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.files = dict(FILES)
        self.avatar: dict[str, Any] = copy.deepcopy(AVATAR)
        self.recipe: dict[str, Any] | None = copy.deepcopy(RECIPE)

    def folder(self) -> Path:
        folder = self.dir / f"a{len(list(self.dir.iterdir()))}"
        self.files["avatar.json"] = json.dumps(self.avatar).encode()
        self.files.pop("recipe.json", None)
        if self.recipe is not None:
            self.files["recipe.json"] = json.dumps(self.recipe).encode()
        aimago._save(self.files, folder)
        return folder

    def check(self) -> aimago.Report:
        return aimago.check(self.folder())

    def wrong(self, text: str) -> None:
        r = self.check()
        self.assertTrue(any(text in x for x in r.wrong), r.wrong)

    def note(self, text: str) -> None:
        r = self.check()
        self.assertEqual(r.wrong, [])
        self.assertTrue(any(text in x for x in r.notes), r.notes)

    def body(self, name: str) -> dict[str, Any]:
        return next(b for b in self.avatar["bodies"] if b["id"] == name)

    def change_glb(self, name: str, change: Any) -> None:
        doc, binary = aimago.read_glb(self.files[name])
        change(doc)
        self.files[name] = aimago.write_glb(doc, binary)

    # ---- the example

    def test_example_is_valid_and_says_what_it_can(self) -> None:
        r = aimago.check(EXAMPLE)
        self.assertEqual(r.wrong, [])
        self.assertEqual(len(r.bodies), 3)
        self.assertFalse([n for n in r.notes if "RIGHTS" in n or "DANGER" in n])

    def test_example_is_what_the_tool_makes(self) -> None:
        make_example.main(self.dir / "new")
        for p in (self.dir / "new").rglob("*"):
            if p.is_file() and p.suffix != ".aivox":
                name = p.relative_to(self.dir / "new").as_posix()
                self.assertEqual(p.read_bytes(), FILES[name], name)

    def test_shared_definitions_are_the_same(self) -> None:
        for a, b in ((aimago.SCHEMA, aivox.SCHEMA), (aimago.RECIPE, aimago.SCHEMA)):
            for name in a["$defs"].keys() & b["$defs"].keys():
                self.assertEqual(a["$defs"][name], b["$defs"][name], name)

    def test_pack_unpack_gives_the_same(self) -> None:
        a, b = self.dir / "a.aimago", self.dir / "b.aimago"
        aimago.pack(EXAMPLE, a)
        aimago.pack(EXAMPLE, b)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        aimago.unpack(a, self.dir / "out")
        back = aimago.read(self.dir / "out")
        self.assertEqual(back.pop("mimetype"), aimago.MIMETYPE)
        self.assertEqual(back, {k: v for k, v in FILES.items() if k != "mimetype"})
        with self.assertRaises(aimago.Invalid):
            aimago.unpack(a, self.dir / "out")  # not over what is there

    def test_export(self) -> None:
        aimago.export(EXAMPLE, self.dir / "all")
        self.assertEqual((self.dir / "all/glb/bodies/nub.glb").read_bytes(), FILES["bodies/nub.glb"])
        self.assertTrue((self.dir / "all/vrm/bodies/wave.vrma").is_file())
        aimago.export(EXAMPLE, self.dir / "one", "pixel")
        self.assertEqual(sorted(p.name for p in (self.dir / "one/pixel").rglob("*.*")),
                         ["body.json", "body.png", "eyes.png", "mouth.png"])
        with self.assertRaises(aimago.Invalid):
            aimago.export(EXAMPLE, self.dir / "none", "nobody")

    # ---- without the recipe

    def everything(self, path: Path) -> bytes:
        """All that is in the file, also what is packed a second time inside."""
        out = b""
        for name, data in aimago.read(path).items():
            out += name.encode() + data
            if data[:4] == b"\x89PNG":
                out += b"".join(data[at + 8:end - 4] for _, at, end in aimago._png(data))
        return out

    def test_share_leaves_nothing_of_the_recipe(self) -> None:
        # the same prompt in every place a program could have left it
        words = (PROMPT + " at /home/somebody/ComfyUI").encode()
        front = with_chunk(self.files["references/front.png"], b"tEXt", b"prompt\0" + words)
        front = with_chunk(front, b"zTXt", b"workflow\0\0" + zlib.compress(words))
        front = with_chunk(front, b"caBX", words) + words
        self.files["references/front.png"] = front
        doc, binary = aimago.read_glb(self.files["bodies/nub.glb"])
        badge = with_chunk(make_example.badge_picture(), b"iTXt", b"prompt\0\0\0\0\0" + words)
        binary += bytes(-len(binary) % 4)
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(badge)})
        doc["images"][0]["bufferView"] = len(doc["bufferViews"]) - 1
        doc["nodes"][0]["extras"] = {"prompt": words.decode()}
        doc["buffers"][0]["byteLength"] = len(binary + badge)
        self.files["bodies/nub.glb"] = aimago.write_glb(doc, binary + badge)
        folder = self.folder()
        full, shared = self.dir / "full.aimago", self.dir / "shared.aimago"
        aimago.pack(folder, full)
        self.assertIn(PROMPT.encode(), self.everything(full))
        gone = aimago.share(full, shared)

        r = aimago.check(shared)
        self.assertEqual((r.wrong, r.notes), ([], []))
        data = self.everything(shared)
        for text in (PROMPT, "somebody", "KSampler", "Example Image Model", "Too stern", "recipe", "leftLowerArm\": [",
                     "text, letters, people"):
            self.assertNotIn(text.encode(), data, text)
        self.assertEqual({n for n in aimago.read(shared) if "recipe" in n or "idea" in n}, set())
        for what in ("recipe.json", "'prompt'", "'workflow'", "caBX", "data after the end", "picture 'badge'", "extras"):
            self.assertTrue(any(what in x for x in gone), (what, gone))
        # the pictures and the body still are what they were
        files = aimago.read(shared)
        self.assertEqual(files["references/front.png"], FILES["references/front.png"])
        self.assertEqual(aimago.morphs_of(aimago.read_glb(files["bodies/nub.glb"])[0]),
                         {"Happy", "Surprised", "Sad", "Blink", "MouthOpen"})

    def test_share_stops_if_a_prompt_is_somewhere_else(self) -> None:
        assert self.recipe
        self.avatar["description"] = "Made with: " + self.recipe["steps"][0]["prompt"]
        with self.assertRaisesRegex(aimago.Invalid, "still in it"):
            aimago.share(self.folder(), self.dir / "x.aimago")
        self.assertFalse((self.dir / "x.aimago").exists())

    def test_share_takes_strange_parts_out_of_a_glb(self) -> None:
        data = FILES["bodies/nub.glb"]
        more = data + struct.pack("<I4s", 8, b"NOTE") + b"secret  "
        more = more[:8] + struct.pack("<I", len(more)) + more[12:]
        clean, gone = aimago.clean_glb(more)
        self.assertEqual((clean, len(gone)), (data, 1))

    def test_personal_is_not_shared(self) -> None:
        self.avatar["use"] = "personal"
        with self.assertRaisesRegex(aimago.Invalid, "personal use"):
            aimago.share(self.folder(), self.dir / "x.aimago")

    def test_jpeg_and_webp_are_cleaned(self) -> None:
        def part(marker: int, data: bytes) -> bytes:
            return bytes((0xFF, marker)) + struct.pack(">H", len(data) + 2) + data
        size = part(0xC0, b"\x08" + struct.pack(">HH", 20, 30) + b"\x01\x01\x11\0")
        scan = part(0xDA, b"\x01\x01\0\0\x3f\0") + b"picture\xff\0more"
        jpeg = b"\xff\xd8" + part(0xE0, b"JFIF\0") + part(0xE1, b"Exif\0\0secret") + part(0xFE, b"secret") + size + scan + b"\xff\xd9"
        clean, gone = aimago.clean_picture(jpeg + b"secret")
        self.assertEqual(aimago.picture_size(clean), ("jpg", 30, 20))
        self.assertEqual(gone, ["APP1", "comment", "data after the end"])
        self.assertNotIn(b"secret", clean)
        self.assertIn(b"picture\xff\0more\xff\xd9", clean)
        # a second picture behind the first, and a comment between two passes of a progressive one
        clean, gone = aimago.clean_picture(b"\xff\xd8" + size + scan + part(0xFE, b"secret") + scan + b"\xff\xd9" + jpeg)
        self.assertEqual(clean, b"\xff\xd8" + size + scan + scan + b"\xff\xd9")
        self.assertEqual(gone, ["comment", "data after the end"])
        with self.assertRaises(aimago.Invalid):
            aimago.clean_picture(jpeg[:-2])

        def riff(*parts: tuple[bytes, bytes]) -> bytes:
            body = b"WEBP" + b"".join(n + struct.pack("<I", len(d)) + d + bytes(len(d) % 2) for n, d in parts)
            return b"RIFF" + struct.pack("<I", len(body)) + body
        webp = riff((b"VP8X", bytes((0x1C, 0, 0, 0, 29, 0, 0, 19, 0, 0))), (b"VP8L", b"picture"), (b"EXIF", b"secret"),
                    (b"XMP ", b"secret2"))
        clean, gone = aimago.clean_picture(webp)
        self.assertEqual(aimago.picture_size(clean), ("webp", 30, 20))
        self.assertEqual(gone, ["EXIF", "XMP"])
        self.assertEqual(clean, riff((b"VP8X", bytes((0x10, 0, 0, 0, 29, 0, 0, 19, 0, 0))), (b"VP8L", b"picture")))

    # ---- rights

    def test_a_limit_goes_through_to_everything_made_from_it(self) -> None:
        self.avatar["sources"]["concept"] = {
            "title": "First picture", "license": "LicenseRef-own", "use": "commercial",
            "models": [{"name": "Some Image Model", "version": "2.1", "license": "Some Research License",
                        "use": "non-commercial"}]}
        self.avatar["sources"]["body"]["made_from"] = ["concept"]
        folder = self.folder()
        r = aimago.check(folder)
        rights = [n for n in r.notes if "RIGHTS" in n]
        self.assertEqual(r.wrong, [])
        self.assertEqual(len(rights), 7, rights)  # four pictures and three bodies, but not the voice
        self.assertIn("non-commercial use only, because of the model Some Image Model 2.1 (Some Research License)", rights[0])
        aimago.share(folder, self.dir / "shared.aimago")  # without the recipe, the limit is still there
        self.assertEqual([n for n in aimago.check(self.dir / "shared.aimago").notes if "RIGHTS" in n], rights)
        self.avatar["use"] = "non-commercial"
        self.assertFalse([n for n in self.check().notes if "RIGHTS" in n])
        self.avatar["sources"]["concept"]["made_from"] = ["body"]  # a circle doesn't hang it
        self.assertEqual(self.check().wrong, [])

    def test_a_licence_that_says_otherwise(self) -> None:
        for licence in ("CC-BY-NC-4.0", "Example Research License", "Non-Commercial"):
            self.avatar["sources"]["body"]["license"] = licence
            self.note("says commercial use, but its licence is")

    def test_what_the_vrm_says_counts_too(self) -> None:
        def change(doc: dict[str, Any]) -> None:
            meta = doc["extensions"]["VRMC_vrm"]["meta"]
            for key in ("commercialUsage", "allowRedistribution", "avatarPermission"):
                del meta[key]  # what is missing is forbidden
        self.change_glb("bodies/nub.vrm", change)
        r = self.check()
        for word in ("commercialUsage", "allowRedistribution", "avatarPermission"):
            self.assertTrue(any(word in n for n in r.notes), word)

    def test_sources_must_be_there(self) -> None:
        self.avatar["voice"]["source"] = "nowhere"
        self.wrong("source 'nowhere' isn't in sources")

    def test_a_real_person(self) -> None:
        self.avatar["depicts"] = "person"
        self.wrong("person goes with depicts")
        self.avatar["person"] = {"name": "Sam Example", "consent": "Sam agreed on 2026-01-01."}
        self.assertEqual(self.check().wrong, [])
        self.avatar["depicts"] = "nobody"
        self.wrong("person goes with depicts")

    # ---- the recipe

    def test_recipe(self) -> None:
        assert self.recipe
        self.recipe["steps"][0]["approved"] = False
        self.avatar["look"]["references"][0]["file"] = "recipe/idea-1.png"
        self.wrong("was not approved")

    def test_workflows_are_looked_at(self) -> None:
        graph = make_example.graph(1)
        graph["8"] = {"class_type": "RunPythonCode", "inputs": {"code": "x", "dir": "C:\\Users\\somebody"}}
        self.files["recipe/idea-1.json"] = json.dumps(graph).encode()
        r = self.check()
        for text in ("no tool says it brings the nodes RunPythonCode", "DANGER", "1 paths of somebody's computer"):
            self.assertTrue(any(text in n for n in r.notes), r.notes)
        self.assertFalse(any("somebody" in n.replace("somebody's computer", "") for n in r.notes))
        screen = {"nodes": [{"type": "KSampler"}, {"type": "abc"}],
                  "definitions": {"subgraphs": [{"id": "abc", "nodes": [{"type": "SaveImage"}]}]}}
        self.assertEqual(aimago.nodes_of(screen), {"KSampler", "SaveImage"})

    def test_keys_are_refused_and_not_shown(self) -> None:
        assert self.recipe
        for settings in ({"api_key": "0123"}, {"header": "sk-" + "a1" * 12}):
            self.recipe["steps"][0]["settings"] = settings
            r = self.check()
            self.assertTrue(any("looks like a key" in x for x in r.wrong))
            self.assertFalse(any(next(iter(settings.values())) in x for x in r.wrong))

    # ---- bodies

    def test_glb(self) -> None:
        b = self.body("glb")
        b["expressions"]["angry"] = {"morphs": {"Angry": 1}}
        self.wrong("angry needs the morph target 'Angry'")
        del b["expressions"]["angry"]
        b["movements"]["bow"] = [{"clip": "Bow"}]
        self.wrong("bow needs the movement 'Bow', which is there 0 times")
        del b["movements"]["bow"]
        b["skeleton"]["hips"] = "Pelvis"
        self.wrong("hips should be 'Pelvis', which is there 0 times")
        del b["skeleton"]["hips"]
        self.wrong("the skeleton has no hips")
        b["expressions"]["grumpy"] = {"morphs": {}}
        self.wrong("'grumpy' isn't in the vocabulary")

    def test_vrm_that_lost_its_data(self) -> None:
        """What Blender makes of a VRM without the add-on."""
        self.change_glb("bodies/nub.vrm", lambda doc: doc.pop("extensions"))
        self.wrong("has no VRM data in it")

    def test_empty_presets_are_no_expressions(self) -> None:
        """What Blender's VRM add-on makes of it."""
        self.change_glb("bodies/nub.vrm", lambda doc: doc["extensions"]["VRMC_vrm"]["expressions"]["preset"].update(
            angry={"isBinary": False, "morphTargetBinds": []}))
        self.assertNotIn("angry", self.check().bodies[0])

    def test_vrm_says_things_once(self) -> None:
        self.body("vrm")["expressions"] = {}
        self.wrong("expressions is in the VRM already")

    def test_old_vrm(self) -> None:
        self.change_glb("bodies/nub.vrm", lambda doc: doc.update(extensions={"VRM": {}}))
        self.wrong("is VRM 0.x")

    def test_glb_that_needs_other_files(self) -> None:
        for uri in ("https://example.org/x.png", "../x.png", "x.png"):
            self.change_glb("bodies/nub.glb", lambda doc: doc["images"][0].update(uri=uri))
            self.wrong("needs another file")

    def test_broken_glb(self) -> None:
        good = FILES["bodies/nub.glb"]
        for data in (b"", good[:-4], b"glTF" + bytes(20), aimago.write_glb({"nodes": 3}, b""),
                     aimago.write_glb({"meshes": [{"extras": {"targetNames": 3}}]}, b"")):
            self.files["bodies/nub.glb"] = data
            self.assertTrue(self.check().wrong)

    def test_sprites(self) -> None:
        b = self.body("pixel")
        b["mouth"]["aa"] = {"mouth": 6}
        self.wrong("aa: there is no cell 6")
        b["mouth"]["aa"] = {"nose": 0}
        self.wrong("there is no cell 0 in a layer 'nose'")
        del b["mouth"]["aa"]
        b["movements"]["idle"][0]["ms"] = [1000, 1000, 1000]
        self.wrong("ms needs one number or one per frame")
        b["movements"]["idle"] = [{"frames": [99]}]
        self.wrong("idle: there is no cell 99")
        b["cell"] = [50, 56]
        self.wrong("can't be cut into cells")
        del b["movements"]["idle"]
        self.wrong("idle is missing")

    def test_a_codex_pet_fits_as_it_is(self) -> None:
        """8 x 9 cells of 192 x 208, a row for each state. Only avatar.json has to be written."""
        self.files["pet.png"] = empty_png(1536, 1872)

        def row(n: int, frames: int, **more: Any) -> dict[str, Any]:
            return {"frames": [8 * n + i for i in range(frames)], "ms": [120], "loop": True, **more}
        self.avatar["bodies"] = [{
            "id": "pet", "kind": "sprites", "source": "body", "cell": [192, 208], "pivot": [96, 200],
            "layers": [{"name": "body", "file": "pet.png"}],
            "movements": {"idle": [row(0, 6)], "run": [row(1, 8, direction="right"), row(2, 8, direction="left")],
                          "wave": [row(3, 4)], "jump": [row(4, 5)], "error": [row(5, 8)], "waiting": [row(6, 6)],
                          "working": [row(7, 6)], "x-review": [row(8, 6)]}}]
        self.assertEqual(self.check().wrong, [])

    def test_pictures_per_expression_fit(self) -> None:
        """One whole picture for each mood, as chat characters have them."""
        self.files["moods.png"] = empty_png(3 * 256, 256)
        self.avatar["bodies"] = [{
            "id": "moods", "kind": "sprites", "source": "body", "cell": [256, 256], "pivot": [128, 256],
            "layers": [{"name": "body", "file": "moods.png"}], "movements": {"idle": [{"frames": [0], "loop": True}]},
            "expressions": {"happy": {"body": 1}, "sad": {"body": 2}}}]
        self.assertEqual(self.check().wrong, [])

    def test_only_a_look(self) -> None:
        for key in ("bodies", "voice", "preview"):
            del self.avatar[key]
        self.recipe = None
        self.assertEqual(self.check().wrong, [])

    def test_voice(self) -> None:
        self.files["voice/sample.aivox"] = b"no"
        self.wrong("voice/sample.aivox: not a readable zip")

    # ---- the container

    def test_bad_archives(self) -> None:
        def archive(*entries: tuple[str, bytes], mimetype: bytes = aimago.MIMETYPE, link: bool = False) -> aimago.Report:
            path = self.dir / "bad.aimago"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("mimetype", mimetype)
                for name, data in entries:
                    e = zipfile.ZipInfo(name)
                    e.external_attr = (stat.S_IFLNK if link else 0o644) << 16
                    z.writestr(e, data)
            return aimago.check(path)
        for name in ("../x", "/x", "a/../x", "a:b"):
            self.assertIn("path not allowed", archive((name, b"")).wrong[0])
        self.assertIn("mimetype", archive(mimetype=aivox.MIMETYPE).wrong[0])
        self.assertIn("link", archive(("a", b"b"), link=True).wrong[0])
        self.assertIn("avatar.json is missing", archive().wrong[0])
        self.assertIn("too big", archive(("avatar.json", b" " * ((1 << 20) + 1))).wrong[0])

    def test_paths_in_avatar_json(self) -> None:
        self.avatar["preview"]["image"] = "../../secret.png"
        self.wrong("is not allowed")

    def test_nonsense(self) -> None:
        for text in (b"[]", b"3", b"{", b'{"bodies": 3}', b'{"bodies": [3, {"kind": "4d"}]}'):
            files = {"avatar.json": text}
            folder = self.dir / f"n{len(list(self.dir.iterdir()))}"
            aimago._save(files, folder)
            self.assertTrue(aimago.check(folder).wrong, text)

    def test_command_line(self) -> None:
        def run(*args: Any) -> tuple[int, str]:
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = aimago.main([str(a) for a in args])
            return code, out.getvalue()
        full = self.dir / "x.aimago"
        self.assertEqual(run("pack", EXAMPLE, full)[0], 0)
        self.assertEqual(run("share", full, self.dir / "y.aimago")[0], 0)
        self.assertEqual(run("unpack", full, self.dir / "u")[0], 0)
        self.assertEqual(run("export", full, self.dir / "e", "--body", "glb")[0], 0)
        code, text = run("check", self.dir / "y.aimago")
        self.assertEqual(code, 0)
        self.assertTrue(text.endswith("valid\n"))
        self.assertEqual(run("check", self.dir / "nothing")[0], 1)


if __name__ == "__main__":
    unittest.main()
