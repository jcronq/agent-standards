# Agent standards

Small, open file formats for AI agents: what makes an agent sound, look and behave
the way it does, in files that can be opened, changed and passed on.

| Standard | What it is | Status |
|---|---|---|
| [aivox](aivox/README.md) | A voice in one file, the way a font is a typeface in one file, and [catalogs](aivox/catalog.md) to find voices | Draft 0.4 |
| [aimago](aimago/README.md) | An avatar in one file: what a character looks like, and bodies for it in 3D and as sprites | Draft 0.1 |

## Principles

- **One file is one thing.** You swap a voice without changing who the agent is.
- **Open it and look.** A readable text file says what is inside. No special tools needed.
- **Data only.** Nothing in a file is ever run.
- **What is missing is left out.** A program works with what a file has and never
  makes up the rest.
- **Keep the original.** Models come and go. What a thing can be made from again is in the
  file, next to what today's programs need.
- **Say where it came from.** Every recording names its source and its licence.

## Status

Drafts can change without notice until version 1.0. Issues and proposals are welcome.

## Licence

[MIT](LICENSE), for the texts, the schemas and the code.
