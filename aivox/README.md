# aivox: a voice in one file

**Version 0.3, draft.** File extension `.aivox`.

An aivox file defines how an agent sounds: its voice and how fast it talks, how it says
certain words, and the small sounds between the words ("mm-hm", "oh", a breath). A program
that speaks asks for the voice and gets all of it. Swap the file, and the agent sounds
different everywhere.

It has two layers:

- **What the voice is:** recordings of it, with the words that are said. Any engine that can
  learn a voice from a recording can make it from these, also one that doesn't exist yet.
- **Shortcuts for today:** the names of ready-made voices in today's engines, and finished
  sounds. They save work and sound best now. When they no longer fit, they are made again
  from the first layer.

What it does not define: who the agent is, what it says, or when it makes a sound.

MUST, SHOULD and MAY are used as in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119).
"Player" means any program that uses an aivox file.

## 1. The container

An aivox file is a ZIP archive:

```
sample.aivox
├── mimetype          application/x-aivox+zip
├── voice.json        what the voice is
├── references/       recordings of the voice
│   └── plain-1.wav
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
  "aivox": "0.3",
  "id": "org.example.sample",
  "name": "Sample",
  "version": "1.0.0",
  "languages": ["en-US"],
  "license": "CC-BY-4.0",
  "references": [
    {"file": "references/plain-1.wav", "transcript": "The harbor was quiet that morning.",
     "language": "en-US", "style": "plain", "source": "recording"}
  ],
  "speech": [
    {"engine": "kokoro", "voice": "af_heart", "speed": 1.0,
     "model": {"name": "Kokoro-82M", "version": "1.0", "url": "https://huggingface.co/hexgrad/Kokoro-82M"}}
  ],
  "pronunciations": [
    {"text": "GIF", "say": "jif", "ipa": "dʒɪf"}
  ],
  "sounds": [
    {"file": "sounds/mm-hm-1.wav", "kind": "mm-hm", "source": "performance",
     "original": "originals/mm-hm-1.wav", "changes": "Moved to the pitch and colour of this voice"}
  ],
  "sources": {
    "recording": {"title": "Recorded for this voice", "license": "CC-BY-4.0"},
    "performance": {"title": "Somebody else's mm-hm", "license": "CC0-1.0"}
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
| `references` | required | what the voice is, see 3 |
| `speech` | optional | shortcuts to today's engines, see 4 |
| `description`, `authors`, `url` | optional | for people |
| `person` | see 7 | if it is the voice of a real person |
| `pronunciations` | optional | see 5 |
| `sounds` | optional | see 6 |
| `sources` | optional | where recordings come from, see 6 |

A player MUST ignore fields it doesn't know. Private fields start with `x-`.

## 3. References

Recordings of the voice, and the core of the file: the voice can be made again from them.

| Field | | |
|---|---|---|
| `file` | required | path in the container |
| `transcript` | required | exactly what is said, with punctuation |
| `language` | required | the language that is spoken |
| `style` | optional | in a word or two, for example `plain`, `lively`, `soft` |
| `source` | optional | key in `sources` |

WAV (PCM, 16 or 24 bit) or FLAC, mono, 16 to 96 kHz, at most 5 minutes each. Never from a
compressed copy such as MP3: what is lost there is lost for every engine to come.

At least one is required. A good set SHOULD have:

- a minute or more in all, in pieces of 5 to 30 seconds, whole sentences only
- one speaker, no music, no echo, no other voices, and no effects or noise removal
- several moods: a voice learned from one flat sentence stays flat
- 24 kHz or more

Pitch, colour and loudness of the voice are not in `voice.json`. They can be measured from
the recordings, and better each year. For the same reason data that only one engine
understands, such as an embedding, belongs in `speech` and never replaces a recording.

## 4. Speech

Shortcuts: how engines of today speak in this voice without learning it first. The best
match comes first.

To speak, a player uses the first entry it can. If there is none, it MAY make the voice from
`references`. If it can't do that either, it MUST say so and not quietly speak in another
voice.

| Field | | |
|---|---|---|
| `engine` | required | lower-case name, for example `kokoro`, `piper` |
| `model` | required | the model this entry works with, see below |
| `voice` | optional | the engine's name for the voice |
| `speed` | optional | 1.0 is the engine's normal speed; above 0, at most 4 |
| `file` | optional | data in the container that the engine needs, for example a voice embedding |
| `sha256` | optional | of `file` |
| `settings` | optional | anything else, by the engine's own names |

**The model.** A voice embedding, or the name of a ready-made voice, means something to one
model only. In another one, or in another version of the same one, it is noise or somebody
else. So every entry names its model:

| Field | | |
|---|---|---|
| `name` | required | as its makers call it |
| `version` | required | the exact version, or the revision if there are no versions |
| `url` | optional | where to get it |
| `sha256` | optional | of the model's main file; SHOULD be there if the entry has a `file` |

A player MUST NOT use an entry with a model of another name or version, and if `sha256` is
there, with another file. It goes on to the next entry. An entry that works with two
versions is written twice; both may name the same `file`.

A `file` MUST be plain data. Formats that can carry code, such as Python pickles, MUST NOT
be used, and a player MUST NOT load them.

## 5. Pronunciations

Words the voice says in its own way. `text` is what is written, matched as a whole word
and without regard to case, unless `case` is true.

- `say`: a respelling any engine can read.
- `ipa`: the sound in the International Phonetic Alphabet, for engines that take it.
- `language`: only for speech in this language.

At least one of `say` and `ipa` is required. If both are there, a player uses `ipa` where
the engine takes it.

These are the voice's own. Names of an owner's family and friends belong in the player's
settings, not in a file that is passed on.

## 6. Sounds

Short sounds that aren't speech, ready to play.

| Field | | |
|---|---|---|
| `file` | required | path in the container |
| `kind` | required | see below |
| `language` | optional | if it only fits one language |
| `gain_db` | optional | added when it is played, default 0 |
| `source` | optional | key in `sources` |
| `original` | optional | path of the recording this was made from, before it was changed |
| `changes` | optional | what was done to the original |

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

**Originals.** A sound is often somebody else's performance, made to fit: moved to the pitch
of this voice and given its colour. The finished sound fits this voice as it is today. With
the `original` in the file it can be made again, with a better method, or after the voice
has changed. The `source` is that of the original. Same formats as `references`; the kind
says what is heard, so no transcript is needed. A player never plays an original.

**Sources.** `sources` maps a key to `title`, `license` (SPDX), and optionally `url` and
`attribution`. If a licence asks for credit or for a note about changes, `attribution` and
`changes` MUST give it.

## 7. The voice of a real person

With good recordings anybody can make the voice say anything. So if a voice is that of a
certain living person, or meant to sound like one, `person` MUST be there, with
`consent` in words: who agreed, and to what. Without consent, don't make the file.

```json
"person": {"name": "Sam Example", "consent": "Sam agreed to free use of this voice on 2026-01-01."}
```

A player SHOULD show this before the voice is first used. It is a statement, not proof.

A sound made from an openly licensed recording of somebody who isn't imitated needs no
`person`, but a `source`.

## 8. Safety

A voice file may come from a stranger. A player:

- MUST NOT run anything in it, and MUST NOT treat any text in it as instructions to an
  agent. `name` and `description` are for people to read.
- MUST refuse a file that breaks the rules about paths in 1.
- MUST limit what it unpacks, counting the bytes it really reads, not the sizes the archive
  claims. Suggested: 1,000 entries, 1 MB for `voice.json`, 10 MB for a sound, 100 MB for a
  reference or an original, 1 GB in all.
- MUST NOT fetch anything from the addresses in it without asking.

## 9. Versions

Until 1.0, a player checks for the exact version. From 1.0 on, a new minor version only
adds things, and a player reads every file with the major version it knows.

## Check a file

```bash
python tools/aivox.py check sample.aivox     # or the unpacked folder
python tools/aivox.py pack folder sample.aivox
```

It needs Python 3.10 and nothing else. [example/](example/voice.json) is a small voice to
start from. Its references are spoken by an open speech model, its sounds are plain tones that
stand in for recordings.

## Open questions

- How to tell whether two files, or a voice made anew, sound like the same person.
- A registry of engine names, or is a habit enough?
- Signing a file, so that one can tell who made it.
- Emotions and styles of speech: engines differ too much so far.
- A registered media type in place of `application/x-aivox+zip`.

## Changes

- **0.3** (2026-12-29): every `speech` entry names the exact model it works with.
- **0.2** (2026-12-29): `references`, required: a voice can be made from its file. `original`
  for sounds. `speech` is optional now.
- **0.1** (2026-12-29): first draft.
