# aimigo: an avatar in one file

**Version 0.1, draft.** File extension `.aimigo`.

An aimigo file defines how an agent looks: what the character is, and bodies for it that
programs can show today, in 3D, as sprites, or both. Swap the file, and the agent looks
different everywhere. It is the sibling of [aivox](../aivox/README.md), which does the same
for the voice.

It has three layers:

- **What the character looks like:** approved pictures from all sides, a description, colours.
  Any tool can build a body again from these, also one that doesn't exist yet.
- **Bodies for today:** ready to use, as VRM, GLB or sprite sheets. They save work and look
  best now. When they no longer fit, they are made again from the first layer.
- **How it was made,** the recipe: prompts, models, seeds, workflows. Optional, for whoever
  goes on working on the character. It is left out when the file is given away.

It brings no 3D format of its own. 3D is [glTF 2.0](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)
and [VRM 1.0](https://github.com/vrm-c/vrm-specification), so a body opens in the programs that
know those. What aimigo adds is everything around it: the look, several bodies of one
character, one set of names for what they can do, and where it all comes from.

What it does not define: who the agent is, what it knows or remembers, what it says, or when
it smiles.

MUST, SHOULD and MAY are used as in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119).
"Player" means any program that uses an aimigo file.

## 1. The container

An aimigo file is a ZIP archive:

```
nub.aimigo
├── mimetype          application/x-aimigo+zip
├── avatar.json       what the character is, and what is in the file
├── recipe.json       how it was made, if it comes along
├── preview/nub.png   a picture to choose by
├── references/       what the character looks like
├── bodies/           3D
├── sprites/          2D
├── voice/            an aivox file
└── recipe/           what only the recipe needs
```

- `mimetype` MUST be the first entry, stored without compression, and contain exactly
  `application/x-aimigo+zip`, with no line break.
- `avatar.json` MUST be in the root, UTF-8, and valid against
  [aimigo.schema.json](aimigo.schema.json). `recipe.json`, if it is there, MUST be in the root
  and valid against [recipe.schema.json](recipe.schema.json).
- Every other file MUST be named in one of the two. A player ignores files that are not.
- Folder names are a habit, not a rule. Paths use `/`, are relative to the root, and MUST
  NOT start with `/`, contain `\` or `:`, or have a part that is empty, `.` or `..`.
- Entries MUST be stored or deflated. No encryption, no links.

A player SHOULD also take the unpacked folder. The `mimetype` file MAY be missing there.

## 2. avatar.json

The whole of it: [example/avatar.json](example/avatar.json).

| Field | | |
|---|---|---|
| `aimigo` | required | version of this standard the file follows |
| `id` | required | stays the same for all versions of a character; reversed domain name |
| `name` | required | for people |
| `version` | required | of this character, [semantic versioning](https://semver.org) |
| `license` | required | [SPDX](https://spdx.org/licenses/) expression for the file as a whole |
| `use` | required | what the file may be used for, see 7 |
| `depicts` | required | `nobody` or `person`, see 8 |
| `look` | required | what the character looks like, see 3 |
| `sources` | required | where the parts come from, see 7 |
| `bodies` | optional | see 4 to 6 |
| `voice` | optional | see below |
| `person` | see 8 | if it is a real person |
| `preview` | SHOULD be there | `image`: PNG, JPEG or WebP, at most 1 MB and 2 million pixels |
| `description`, `authors`, `url`, `tags` | optional | for people |

A player MUST ignore fields it doesn't know. Private fields start with `x-`.

**Voice.** Either an aivox file in the container, `{"file": "voice/nub.aivox", "source": "voice"}`,
or the name of one, `{"id": "org.example.voice", "version": "1.0.0", "url": "https://..."}`. A player
MUST NOT fetch it without asking.

## 3. The look

The core of the file.

| Field | | |
|---|---|---|
| `description` | required | in words: what must be the same in every body |
| `references` | required | pictures, at least one |
| `height` | optional | in metres, from the ground to the highest point |
| `palette` | optional | `name` and `color` (`#rrggbb`, sRGB) |

Each reference:

| Field | | |
|---|---|---|
| `file` | required | path in the container |
| `view` | required | `front`, `left`, `right`, `back`, `three-quarter`, `top`, `other` |
| `source` | required | key in `sources` |
| `part` | optional | `whole`, `face`, `hands`, `feet`, `hair`, `clothes`, `detail` |
| `pose` | optional | `t-pose`, `a-pose`, `other` |
| `expression` | optional | see 5 |
| `title` | optional | for people |

`left` shows the character's own left side. PNG, or lossless WebP. JPEG only if there never was
anything better. At most 20 MB and 50 million pixels.

Only pictures that show the character as it should be. What was tried and dropped belongs in
the recipe. A good set SHOULD have:

- the whole character from the front, the side and the back, in T-pose, all at the same scale,
  without perspective, in even light, on a plain background
- the face, large, without an expression, and the hands
- 1024 pixels or more in height

## 4. Bodies

Any number of them, the best first. All are the same character. Each has an `id`, a `kind`, a
`source`, and MAY have a `title`. A player uses the first one it can show. If there is none, it
MAY show the preview, or make a body from the look. It MUST NOT show another character.

### 3D

```json
{"id": "glb", "kind": "3d", "format": "glb", "file": "bodies/nub.glb", "source": "body",
 "skeleton": {"hips": "Hips", "head": "Head"},
 "expressions": {"happy": {"morphs": {"Happy": 1}}},
 "mouth": {"aa": {"morphs": {"MouthOpen": 1}}},
 "eyes": {"blink": {"morphs": {"Blink": 1}}},
 "movements": {"idle": [{"clip": "Idle", "loop": true}]}}
```

(The skeleton is shortened here.)

- **`format`** is `vrm` (VRM 1.0) or `glb` (glTF 2.0, binary). If both are possible, `vrm`
  SHOULD be there: it carries eyes, toon shading and springs for hair and clothes, too.
- **Units and axes** are those of glTF: metres, +Y is up, the character looks towards +Z and
  stands on the origin. At rest it SHOULD be in T-pose.
- **In a VRM,** skeleton and expressions are inside. `skeleton`, `expressions`, `mouth` and `eyes`
  MUST NOT be there a second time.
- **In a GLB,** they are named here. `skeleton` maps the
  [bone names of VRM](https://github.com/vrm-c/vrm-specification/blob/master/specification/VRMC_vrm-1.0/humanoid.md)
  to the names of nodes; if it is there, it MUST have all bones VRM requires. The others map
  the names from 5 to morph targets with a weight from 0 to 1. Names, and not numbers, because
  programs change the order when they save.
- **Movements** are clips in the same file (`clip`), or in a `file` of their own, `.vrma` or `.glb`.
  VRM programs ignore clips inside a VRM, so there it SHOULD be `.vrma` files.
- Everything MUST be in the GLB: no addresses of other files.
- **Springs** exist only in VRM so far. A GLB has none.

Names and weights are in `avatar.json` for a reason. A program that doesn't know VRM throws the
VRM data away when it saves, but it keeps the names of bones, morph targets and clips. So a GLB
can go through such a program and back into the file.

### A 3D body works without its maker's code

However a body was made, simulated or sculpted, what comes out of it is in the file, in parts that
Blender, Unity, Unreal and a web page know: bones, weights, morph targets, clips.

- A body MUST NOT need a program of its own to look right at rest and in the movements that come with it.
  What a simulation found out for a movement, such as folds or a shoulder that bulges, is baked into its
  bones and morph targets.
- Posed freely, a joint may need help. Helper bones SHOULD be driven by VRM's node constraints
  (`VRMC_node_constraint`). In a plain GLB nothing drives them, so there the body SHOULD
  also hold up with the helper bones at rest.
- Morph targets that correct a joint SHOULD have names that say so, and MUST NOT be used as expressions. At
  weight 0 the body only looks rougher, never broken.
- Gravity, bounce and cloth in real time belong to the program that shows the body. VRM's springs are the
  common way to ask for them.
- Before a file is passed on, its bodies SHOULD be opened in two programs that don't come from the maker.

### Sprites

```json
{"id": "pixel", "kind": "sprites", "source": "body",
 "cell": [48, 56], "pivot": [24, 54], "pixels_per_meter": 50, "smooth": false,
 "layers": [{"name": "body", "file": "sprites/body.png"},
            {"name": "eyes", "file": "sprites/eyes.png"},
            {"name": "mouth", "file": "sprites/mouth.png"}],
 "expressions": {"neutral": {"eyes": 0, "mouth": 0}, "happy": {"eyes": 2, "mouth": 1}},
 "mouth": {"aa": {"mouth": 3}},
 "eyes": {"blink": {"eyes": 1}},
 "movements": {"idle": [{"frames": [0, 1], "ms": [700, 500], "shift": [[0, 0], [0, 1]], "loop": true}]}}
```

- **A sheet** is a PNG or WebP, cut into cells of `cell` [width, height] pixels, without gaps.
  Cells are numbered from 0, left to right, then top to bottom.
- **Layers** lie on top of each other, the first at the bottom. Each has one sheet, all have the same
  cell size. The first shows the movement, the others what is on the face. One layer is enough.
- **`pivot`** is the point on the ground between the feet, from the top left corner of a cell.
- `pixels_per_meter` puts it at the right size next to other things. `smooth`: `false` for pixel
  art, `true` (default) for everything else.
- **Expressions, mouth shapes and eyes** name a cell for each layer they change. They are laid over
  each other in the order `neutral`, the expression, the eyes, the mouth. With more than one layer,
  `neutral` MUST be there and name a cell for every layer but the first. An expression that names
  a cell of the first layer replaces the whole picture, as character pictures do that have one
  image for each mood.
- **Movements** have `frames`, and optionally:

| Field | |
|---|---|
| `ms` | how long the frames last, in milliseconds: a list with one number for all, or with one for each. Default `[100]` |
| `loop` | starts again at the end. Default `false` |
| `direction` | where it goes, as the viewer sees it: `left` is the left edge of the picture. Also `right`, `front`, `back`, `front-left` and so on |
| `shift` | for each frame, how far the upper layers move along, in pixels to the right and down |
| `face` | `false`: only the first layer is shown, for frames from the side or from behind |

`idle` MUST be there.

Several entries for one movement and direction are variations. A player SHOULD NOT play the same
one twice in a row.

## 5. What a body can do

The same names for both kinds, so a program says "happy" and doesn't need to know what it
talks to. Own names start with `x-`.

| | |
|---|---|
| Expressions | `neutral` `happy` `angry` `sad` `relaxed` `surprised` |
| Mouth | `aa` `ih` `ou` `ee` `oh` |
| Eyes | `blink` `blinkLeft` `blinkRight` `lookUp` `lookDown` `lookLeft` `lookRight` |
| Movements: what the agent does | `idle` `listening` `thinking` `speaking` `working` `waiting` `done` `error` `sleeping` |
| Movements: gestures | `wave` `nod` `shake` `bow` `shrug` `point` `clap` `jump` `celebrate` `walk` `run` |

The first three rows are the presets of VRM 1.0. In `blinkLeft` and `lookLeft`, left is the
character's own left. Neutral, in 3D, is the body without any morph target.

A movement of the first kind lasts as long as the agent does this. A gesture is played once,
then the body goes back.

### What a body doesn't have

| Missing | Instead |
|---|---|
| an expression | `neutral`. Never another one: a smile at bad news is worse than no expression |
| `ih` | `ee`, then `aa` |
| `ee` | `aa` |
| `ou` | `oh`, then `aa` |
| `oh` | `aa` |
| `aa` | the mouth stays as it is |
| something for the eyes | nothing |
| `working` | `thinking`, then `idle` |
| `waiting` | `listening`, then `idle` |
| `run` | `walk`, then `idle` |
| any other of what the agent does, and `walk` | `idle` |
| another gesture | nothing |
| `idle`, in 3D | the body at rest. Its arms SHOULD be lowered |

## 6. Other formats

- **Live2D, Spine, Rive, MetaHuman:** not in this version. Their licences are about the programs
  that show them, and a file that anybody may open can't rest on that.
- **Blender, FBX, USD, Aseprite:** good for working, not for showing. They MAY come along as
  `documents` in the recipe.
- **Codex pets and pictures per mood** fit without drawing anything again: one layer, and the rows
  of the sheet as movements.
- **KHR_character**, the glTF extensions that Khronos and the VRM Consortium are working on, can
  become a third `format` once they are ratified.

## 7. Sources and what they allow

Every reference, every body and a voice in the file name a `source`. `sources` maps a key to:

| Field | | |
|---|---|---|
| `title` | required | what it is, or who made it |
| `license` | required | SPDX expression, or the licence's name |
| `use` | required | see below |
| `models` | if AI made it | for each model: `name`, `version`, `license`, `use`, optionally `url` |
| `made_from` | optional | keys of other sources it was made from |
| `url`, `attribution` | optional | if a licence asks for credit, `attribution` MUST give it |

**`use`** says what follows from the licence, from the strictest to the freest:

| | |
|---|---|
| `personal` | for yourself. Not to be passed on, so `aimigo.py share` refuses it |
| `non-commercial` | may be used and passed on, but not for money |
| `commercial` | may be used and passed on, for money too |

A part allows only what its source, all models and everything in `made_from` allow. So a body made
after a picture from a model for research only is no more free than that picture. A file SHOULD NOT
claim a freer `use` than its strictest part. `aimigo.py check` warns if it does.

Some licences say a lot about the model and little about its pictures. `use` is what the maker of
the file understood. If in doubt, take the stricter one. It is a statement, not legal advice.

All of this is in `avatar.json` and not in the recipe, so it stays when the recipe is removed.
What a VRM says about itself (`commercialUsage`, `allowRedistribution`, `avatarPermission`) counts as well.
What is missing there is forbidden.

## 8. The likeness of a real person

`depicts` MUST be `person` if the character is a certain real person, or meant to look like one,
also when it is drawn. Then `person` MUST be there, with `consent` in words: who agreed, and to
what. Without consent, don't make the file.

```json
"depicts": "person",
"person": {"name": "Sam Example", "consent": "Sam agreed to free use of this figure on 2026-01-01."}
```

A player SHOULD show this before the avatar is first used. It is a statement, not proof. Consent
to a likeness is not consent to a voice: an aivox file has its own.

## 9. The recipe

`recipe.json` says how the character was made, so that somebody can go on from there.

**`steps`**, each one thing that was made:

| Field | | |
|---|---|---|
| `id` | required | |
| `makes` | required | paths of the results |
| `from` | optional | paths of what went in |
| `approved` | optional | `false` for what was tried and dropped. That MUST NOT be in `look` |
| `model` or `tool` | one required | `name` and `version` of the model, optionally `url`, `file`, `sha256`; or a key in `tools` |
| `prompt`, `negative_prompt`, `seed` | optional | word for word |
| `settings` | optional | anything else, by the tool's own names |
| `workflow` | optional | path of a workflow as data, for example a ComfyUI graph |
| `note` | optional | for people |

**`tools`**: `name`, `version`, optionally `url`, `sha256`, and `nodes`, the kinds of workflow nodes it brings.
**`parameters`**: a `tool` and its `values`: proportions, joints, limits, cloth.
**`documents`**: a `file` and its `title`: source files, such as a `.blend`.

Tools are named, not included. A player MUST NOT run or open anything the recipe names. A workflow
is opened only if the user explicitly asks: it can name files on the computer and load nodes that
run code. Before that, a program SHOULD say which nodes it needs, which of them no tool brings, and
which ones may run code. `aimigo.py check` does.

For programs that know [RO-Crate](https://www.researchobject.org/ro-crate/): a step is a `CreateAction`, `from` its
`object`, `makes` its `result`, model and tool its `instrument`.

**Without the recipe.** To give a file away, remove `recipe.json` and every file that only the recipe
names. That isn't enough: image programs write prompts, workflows and paths into the pictures. So
everything in a picture that isn't needed to show it MUST go as well, also in pictures inside a GLB,
and so MUST `extras` in the GLB, apart from the names of the morph targets. `aimigo.py share` does all
of this and says what it took out. It also removes signed Content Credentials (C2PA), because they can
hold a prompt; `sources` still says where the picture comes from.

## 10. Safety

An avatar file may come from a stranger. A player:

- MUST NOT run anything in it, and MUST NOT treat any text in it as instructions to an agent. That goes
  for prompts and `description`, too.
- MUST refuse a file that breaks the rules about paths in 1.
- MUST limit what it unpacks, counting the bytes it really reads, not the sizes the archive claims.
  Suggested: 1,000 entries, 1 MB for a preview and for each JSON file in the root, 20 MB for a picture,
  200 MB for a 3D body, 1 GB in all.
- MUST NOT fetch anything from the addresses in it without asking.

Keys and passwords MUST NOT be in it. `aimigo.py check` refuses what looks like one.

## 11. Versions

Until 1.0, a player checks for the exact version. From 1.0 on, a new minor version only adds things,
and a player reads every file with the major version it knows.

## The tool

```bash
python3 tools/aimigo.py check nub.aimigo              # or the folder. Says what the bodies can do
python3 tools/aimigo.py pack nub                      # makes nub.aimigo, with the recipe
python3 tools/aimigo.py share nub.aimigo gift.aimigo  # without the recipe
python3 tools/aimigo.py unpack nub.aimigo nub
python3 tools/aimigo.py export nub.aimigo bodies      # the bodies as plain files
```

It needs Python 3.10 and nothing else.

**Into Blender and back.** `export`, then File > Import > glTF 2.0. Mesh, skeleton, weights, morph targets,
movements and textures arrive. When you save: File > Export > glTF 2.0, and put the file back in its place.
Three things to know (Blender 5.3):

- Blender alone throws away everything VRM: bones' roles, expressions, springs, licence. Use the
  [VRM add-on](https://vrm-addon-for-blender.info), or the GLB body.
- Movements are saved frame by frame. What lies between two frames is lost, so set the scene's frame rate first.
- The VRM add-on turns the bones at rest. `.vrma` files still fit, clips made for the old file don't.

[example/](example/avatar.json) is a small robot with three bodies and a small recipe. Its pictures of ideas
are stand-ins: no image model was used. [show.html](show.html) is a plain web page that plays a sprite body.

## Open questions

- Corrections for bent joints: a table in `avatar.json` that says which morph target belongs to which joint
  at which angle. Neither glTF nor VRM has one. Blender calls it a driver, Unreal a Pose Driver, Unity needs
  a script; one table could feed all three. It comes in once it has worked in at least two of them.
- Clothes: several bodies, or parts that can be exchanged?
- Should the strictest `use` be an error and not only a warning?
- A mark for adult characters, so that a program can keep them out?
- Background, props and things in the hand.
- Signing a file, so that one can tell who made it, also without the recipe.
- Catalogs, as for aivox.
- A bigger file with everything that makes an agent: name, manner, an aimigo and an aivox.

## Changes

- **0.1** (2027-01-01): first draft, not published.
  Later that day: a 3D body works without its maker's code (4).
