# aivox: a voice in one file

**Version 0.4, draft.** File extension `.aivox`. How to list voices so that others can find
them: [catalogs](catalog.md).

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
├── preview/          a short sample to choose by, and its picture
│   ├── hello.wav
│   └── hello.png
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
  "aivox": "0.4",
  "id": "org.example.sample",
  "name": "Sample",
  "version": "1.0.0",
  "languages": ["en-US"],
  "license": "CC-BY-4.0",
  "gender": "female",
  "pitch": "medium",
  "tags": ["warm", "calm"],
  "preview": {
    "audio": "preview/hello.wav",
    "transcript": "Hello, this is my voice. Is it the one you were looking for? Take your time.",
    "image": "preview/hello.png"
  },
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
| `gender`, `pitch`, `tags` | optional | to choose by, see below |
| `preview` | SHOULD be there | to listen before choosing, see below |
| `person` | see 7 | if it is the voice of a real person |
| `pronunciations` | optional | see 5 |
| `sounds` | optional | see 6 |
| `sources` | optional | where recordings come from, see 6 |

A player MUST ignore fields it doesn't know. Private fields start with `x-`.

**To choose by.** How the voice sounds, as its maker hears it:

- `gender`: `female`, `male` or `neutral`.
- `pitch`: `low`, `medium` or `high`, among all voices, not among those of one gender.
- `tags`: up to ten plain words such as `warm`, `dry`, `bright`, `calm`, `whispering`.
  In English, so that voices from several makers can be searched together.

The accent is part of the language tag: `en-GB`, `en-IN`, `en-scotland`.

**Preview.** What somebody hears first, and usually all they hear before they choose.

| Field | | |
|---|---|---|
| `audio` | required | path of a short sample, spoken by this voice |
| `transcript` | required | exactly what is said |
| `image` | optional | path of a picture of `audio` |

`audio` has the format of a reference, but lasts at most 15 seconds, and SHOULD last 4 to 8.
It SHOULD be spoken without effects, at the voice's normal speed.

All voices SHOULD say the same words, or they can't be compared. Suggested texts:

| | |
|---|---|
| English | Hello, this is my voice. Is it the one you were looking for? Take your time. |
| German | Hallo, das ist meine Stimme. Ist es die, die du gesucht hast? Lass dir Zeit. |
| French | Bonjour, voici ma voix. Est-ce celle que vous cherchiez ? Prenez votre temps. |
| Spanish | Hola, esta es mi voz. ¿Es la que estabas buscando? Tómate tu tiempo. |
| Italian | Ciao, questa è la mia voce. È quella che cercavi? Prenditi il tuo tempo. |
| Portuguese | Olá, esta é a minha voz. É a que você estava procurando? Não tenha pressa. |

In other languages: the same in translation, in the first of `languages`.

`image` is a PNG, at most 1 MB and 2 million pixels. It shows a spectrogram: time from left
to right, low to high from bottom to top, the louder the brighter, with a line for the melody.
Pictures can only be compared if they are drawn alike, so they SHOULD be 640 by 224 pixels
for 8 seconds (what is longer is cut), 60 to 7680 Hz with every octave equally high, and -90
to -30 dB from dark to bright, where 0 dB is the loudest tone the file can hold.
`aivox.py pack` draws one if it is missing.

The picture is only for looking at. If it and the recording differ, the recording counts,
and a voice MUST NOT be made from the picture.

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
| `file` | optional | name of the model's main file |
| `sha256` | optional | of that file; SHOULD be there if the entry has a `file` of its own |

A player MUST NOT use an entry with a model of another name or version, and if `sha256` is
there, with another file, except for conversions, see below. It goes on to the next entry. An entry that works with two
versions is written twice; both may name the same `file`.

Models are also passed on in other formats, or with rounded numbers (fp16, int8). Such a
conversion is the same model: `name` and `version` are those of the original, and so SHOULD
be `file` and `sha256`. A player that has a conversion MAY use the entry if it knows that it
was made from the file `sha256` stands for. If an entry was tried with a certain conversion,
that one can have an entry of its own.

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
  claims. Suggested: 1,000 entries, 1 MB for `voice.json` and for a picture, 10 MB for a
  sound or a preview, 100 MB for a reference or an original, 1 GB in all.
- MUST NOT fetch anything from the addresses in it without asking.

## 9. Versions

Until 1.0, a player checks for the exact version. From 1.0 on, a new minor version only
adds things, and a player reads every file with the major version it knows.

## The tool

```bash
python3 tools/aivox.py pack sample           # makes sample.aivox out of the folder
python3 tools/aivox.py check sample.aivox    # or the folder, or a catalog
```

To make a catalog, and to get a voice from one: see [catalogs](catalog.md).

It needs Python 3.10 and nothing else. [example/](example/voice.json) is a small voice to
start from. Its references are spoken by an open speech model, its sounds are plain tones that
stand in for recordings.

## Open questions

- How to tell whether two files, or a voice made anew, sound like the same person.
- A registry of engine names, or is a habit enough?
- Signing a file, so that one can tell who made it. An `id` is no proof.
- Licences that want their text passed on with the file: there is no place for it yet.
- Emotions and styles of speech: engines differ too much so far.
- A registered media type in place of `application/x-aivox+zip`.

## Changes

- **0.4** (2026-12-29): [catalogs](catalog.md). `preview`, `gender`, `pitch` and `tags`, to
  choose a voice by. What a conversion of a model is, and `file` for its main file.
- **0.3** (2026-12-29): every `speech` entry names the exact model it works with.
- **0.2** (2026-12-29): `references`, required: a voice can be made from its file. `original`
  for sounds. `speech` is optional now.
- **0.1** (2026-12-29): first draft.
