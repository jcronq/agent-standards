# Catalogs: where to find voices

**Part of aivox 0.4, draft.** A catalog is one JSON file that lists voices, with a sample to
listen to and the address of each file. Anybody can put one on any web space, like a podcast
feed. There is no central list, and a client can use several catalogs.

"Client" means any program that reads a catalog.

## 1. The file

```json
{
  "aivox_catalog": "0.4",
  "title": "Sample voices",
  "url": "https://example.org/voices/",
  "voices": [
    {
      "id": "org.example.sample",
      "version": "1.0.0",
      "name": "Sample",
      "languages": ["en-US"],
      "license": "CC-BY-4.0",
      "description": "Made for this example.",
      "gender": "female",
      "pitch": "medium",
      "tags": ["warm", "calm"],
      "engines": ["kokoro"],
      "preview": {
        "transcript": "Hello, this is my voice. Is it the one you were looking for? Take your time.",
        "audio": "previews/sample.wav",
        "image": "previews/sample.png"
      },
      "aivox": "0.4",
      "file": "sample.aivox",
      "size": 4181316,
      "sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
    }
  ]
}
```

It is UTF-8, valid against [catalog.schema.json](catalog.schema.json), and usually called
`catalog.json`.

| Field | | |
|---|---|---|
| `aivox_catalog` | required | version of this standard the catalog follows |
| `title` | required | for people |
| `url` | optional | page about the catalog |
| `voices` | required | one entry per voice and version |

An entry says what is in the voice file, and where that is:

| Field | | |
|---|---|---|
| `id`, `version`, `name`, `languages`, `license` | required | as in the file |
| `description`, `gender`, `pitch`, `tags` | optional | as in the file |
| `engines` | optional | the engines in the file's `speech` |
| `preview` | SHOULD be there | as in the file, with addresses in place of paths |
| `aivox` | required | version of the standard the file follows |
| `file` | required | address of the voice file |
| `size` | required | of the file, in bytes |
| `sha256` | required | of the file |
| `withdrawn` | see 4 | why the voice was taken back |

Nothing in an entry is new: it can all be taken out of the voice files, preview included. So
making a catalog is one command, see 6. If entry and file differ, the file counts.

A client MUST ignore fields it doesn't know. Private fields start with `x-`.

**Addresses** are `https`, or relative to the address the catalog came from in the end, after
redirects. If a catalog sits where addresses are redirected, `file` SHOULD be a full address.

**The address of a voice** is that of the catalog, `#` and the id, and `@` and the version if
it has to be that one: `https://example.org/voices/catalog.json#org.example.sample@1.0.0`.

So that web pages can show a catalog, it SHOULD be served with
`Access-Control-Allow-Origin: *`.

## 2. Versions

Several versions of a voice are several entries with the same `id`. Together, `id` and
`version` MUST be there only once. A client offers the highest version it can read; versions
such as `2.0.0-beta` only if there is no other, or if somebody asks for one.

What was published never changes: other content is a new version. If a client meets a version
it already has with another `sha256`, it MUST NOT replace its file without asking.

## 3. Getting a voice

A client:

- MUST use `https` only, also after a redirect, and SHOULD NOT send cookies or passwords.
- MUST stop when more arrives than `size` says, and MUST compare size and `sha256` before it
  opens the file. SHOULD take no catalog over 10 MB and no preview over 10 MB.
- MUST check that `id` and `version` in the file are those of the entry.
- MUST treat the file as one from a stranger, whatever catalog it came from: see
  [Safety](README.md#8-safety).
- MUST NOT keep a file that fails one of these checks.
- MUST NOT run anything it gets. Names, descriptions, tags and all other text are for people
  to read: a client shows them as plain text, and never treats them as instructions to an
  agent.
- SHOULD get a voice only when somebody chose it. It MAY look for new versions by itself.

The `sha256` shows that the file is the one the catalog means. It doesn't show that the
catalog can be trusted.

## 4. Taking a voice back

The entry stays, with the reason in `withdrawn`. `file`, `size` and `preview` may go.

```json
{"id": "org.example.sample", "version": "1.0.0", "name": "Sample", "languages": ["en-US"],
 "license": "CC-BY-4.0", "aivox": "0.4",
 "sha256": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
 "withdrawn": "The speaker no longer agrees to its use."}
```

A client MUST NOT offer or fetch a withdrawn version. If it got that file from this catalog,
it SHOULD tell its owner, with the reason, and MUST NOT delete it by itself.

An entry that is simply gone means only that the voice isn't offered here any more.

## 5. Who made it

An `id` is a name, not a proof. Anybody can write any `id` into a file.

- The `id` is chosen by whoever makes the file, from a domain or an account of their own. If
  the voice comes from somebody else, `authors` and `sources` say so, not the `id`.
- A client MUST remember which catalog a voice came from, and take new versions and
  withdrawals only from there.
- The same `id` in another catalog may be a copy, or something else by somebody else. If the
  `sha256` is the same, it is the same file. If not, a client MUST NOT put one in place of the
  other without asking, and shows which catalog each is from.

Whoever controls the web space controls the catalog. To tell for sure who made a file it
would have to be signed, which is still an open question.

## 6. The tool

```bash
python3 tools/aivox.py catalog voices        # every .aivox in the folder
python3 tools/aivox.py check voices/catalog.json
```

This writes `catalog.json` and the folder `previews`. Put it all on a web space together. If
the voice files go somewhere else: `--files-at https://...`. Run it again when voices are
added; `withdrawn`, `title` and `url` are yours to write, and stay.

```bash
python3 tools/aivox.py get https://example.org/voices/catalog.json
python3 tools/aivox.py get https://example.org/voices/catalog.json#org.example.sample
```

The first shows what there is, the second gets a voice, after all the checks above.
