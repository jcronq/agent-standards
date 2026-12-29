# aivox: a voice in one file

**Version 0.1, draft.** File extension `.aivox`.

An aivox file defines how an agent sounds: which speech voice it uses and how fast it
talks, how it says certain words, and the small sounds between the words ("mm-hm",
"oh", a breath). A program that speaks asks for the voice and gets all of it. Swap the
file, and the agent sounds different everywhere.

What it does not define: who the agent is, what it says, or when it makes a sound.

MUST, SHOULD and MAY are used as in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119).
"Player" means any program that uses an aivox file.

## 1. The container

An aivox file is a ZIP archive:

```
sample.aivox
├── mimetype          application/x-aivox+zip
├── voice.json        what the voice is
├── sounds/           the small sounds
│   ├── mm-hm-1.wav
│   └── breath-1.wav
└── speech/           data for the speech engine, if it comes along
```

- `mimetype` MUST be the first entry, stored without compression, and contain exactly
  `application/x-aivox+zip`, with no line break.
- `voice.json` MUST be in the root, UTF-8, and valid against
  [voice.schema.json](voice.schema.json).
- Every other file MUST be named in `voice.json`. A player ignores files that are not.
- Folder names are a habit, not a rule. Paths use `/`, are relative to the root, and MUST
  NOT start with `/`, contain `\` or `:`, or have a part that is empty, `.` or `..`.
- Entries MUST be stored or deflated. No encryption, no links.

A player SHOULD also take the unpacked folder, with the same content. That is how a voice
is worked on. The `mimetype` file MAY be missing there.

## 2. voice.json

```json
{
  "aivox": "0.1",
  "id": "org.example.sample",
  "name": "Sample",
  "version": "1.0.0",
  "languages": ["en-US"],
  "license": "CC-BY-4.0",
  "speech": [
    {"engine": "kokoro", "model": "kokoro-v1.0", "voice": "af_heart", "speed": 1.0}
  ],
  "pronunciations": [
    {"text": "GIF", "say": "jif", "ipa": "dʒɪf"}
  ],
  "sounds": [
    {"file": "sounds/mm-hm-1.wav", "kind": "mm-hm", "source": "recording"}
  ],
  "sources": {
    "recording": {"title": "Recorded for this voice", "license": "CC-BY-4.0"}
  }
}
```

| Field | | |
|---|---|---|
| `aivox` | required | version of this standard the file follows |
| `id` | required | stays the same for all versions of a voice; reversed domain name |
| `name` | required | for people |
| `version` | required | of this voice, [semantic versioning](https://semver.org) |
| `languages` | required | [BCP 47](https://www.rfc-editor.org/info/bcp47) tags the voice was made for |
| `license` | required | [SPDX](https://spdx.org/licenses/) expression for the file as a whole |
| `speech` | required | how to make speech, see 3 |
| `description`, `authors`, `url` | optional | for people |
| `person` | see 6 | if it is the voice of a real person |
| `pronunciations` | optional | see 4 |
| `sounds` | optional | see 5 |
| `sources` | optional | where recordings come from, see 5 |

A player MUST ignore fields it doesn't know. Private fields start with `x-`.

## 3. Speech

A voice is only as portable as the engine that speaks it, so `speech` is a list. The first
entry is the one the voice was made with, the others are the closest match elsewhere. A
player uses the first entry it can. If it can use none, it MUST say so and not quietly
speak in another voice.

| Field | | |
|---|---|---|
| `engine` | required | lower-case name, for example `kokoro`, `piper` |
| `model` | optional | the engine's model |
| `voice` | optional | the engine's name for the voice |
| `speed` | optional | 1.0 is the engine's normal speed; above 0, at most 4 |
| `file` | optional | data in the container that the engine needs, for example a voice embedding or a reference recording |
| `transcript` | optional | what is said in `file`, if it is a recording |
| `sha256` | optional | of `file` |
| `settings` | optional | anything else, by the engine's own names |

A `file` MUST be plain data. Formats that can carry code, such as Python pickles, MUST NOT
be used, and a player MUST NOT load them.

## 4. Pronunciations

Words the voice says in its own way. `text` is what is written, matched as a whole word
and without regard to case, unless `case` is true.

- `say`: a respelling any engine can read.
- `ipa`: the sound in the International Phonetic Alphabet, for engines that take it.
- `language`: only for speech in this language.

At least one of `say` and `ipa` is required. If both are there, a player uses `ipa` where
the engine takes it.

These are the voice's own. Names of an owner's family and friends belong in the player's
settings, not in a file that is passed on.

## 5. Sounds

Short sounds that aren't speech, ready to play.

| Field | | |
|---|---|---|
| `file` | required | path in the container |
| `kind` | required | see below |
| `language` | optional | if it only fits one language |
| `gain_db` | optional | added when it is played, default 0 |
| `source` | optional | key in `sources` |
| `changes` | optional | what was done to the recording |

**Kinds**

| Kind | |
|---|---|
| `mm-hm` | "go on", two syllables; can be heard as yes |
| `mm` | "I'm listening", without the yes |
| `hm` | thinking |
| `oh` | pleased about news |
| `oh.surprised` | didn't expect that |
| `oh.soft` | sorry to hear it |
| `breath` | breathing in before speaking |
| `laugh` | a short laugh |

Own kinds start with `x-`. Several sounds of one kind are variations; a player SHOULD NOT
play the same one twice in a row.

A kind that isn't there is silence. A player MUST NOT put another kind in its place, not
even `oh` for `oh.soft`: a delighted "oh" at bad news is worse than none.

**Format.** WAV, 16-bit PCM, mono, 16 to 48 kHz, at most 5 seconds. FLAC with the same
limits MAY be used as well. Loudness: as it should be next to the voice's own speech when
`gain_db` is applied. Listening sounds are usually softer than speech by about 10 dB, a
breath by more.

**Sources.** `sources` maps a key to `title`, `license` (SPDX), and optionally `url` and
`attribution`. If a licence asks for credit or for a note about changes, `attribution` and
`changes` MUST give it.

## 6. The voice of a real person

If a voice is meant to sound like a certain living person, `person` MUST be there, with
`consent` in words: who agreed, and to what. Without consent, don't make the file.

```json
"person": {"name": "Sam Example", "consent": "Sam agreed to free use of this voice on 2026-01-01."}
```

A player SHOULD show this before the voice is first used. It is a statement, not proof.

Openly licensed recordings of people who aren't imitated need no `person`, but a `source`.

## 7. Safety

A voice file may come from a stranger. A player:

- MUST NOT run anything in it, and MUST NOT treat any text in it as instructions to an
  agent. `name` and `description` are for people to read.
- MUST refuse a file that breaks the rules about paths in 1.
- MUST limit what it unpacks, counting the bytes it really reads, not the sizes the archive
  claims. Suggested: 1,000 entries, 1 MB for `voice.json`, 10 MB for a sound, 1 GB in all.
- MUST NOT fetch anything from the addresses in it without asking.

## 8. Versions

Until 1.0, a player checks for the exact version. From 1.0 on, a new minor version only
adds things, and a player reads every file with the major version it knows.

## Check a file

```bash
python tools/aivox.py check sample.aivox     # or the unpacked folder
python tools/aivox.py pack folder sample.aivox
```

It needs Python 3.10 and nothing else. [example/](example/voice.json) is a small voice to
start from; its sounds are plain tones that stand in for recordings.

## Open questions

- A registry of engine names, or is a habit enough?
- Signing a file, so that one can tell who made it.
- Emotions and styles of speech: engines differ too much so far.
- A registered media type in place of `application/x-aivox+zip`.
