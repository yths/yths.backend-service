# Documentation Style

Conventions every documentation file in this repository follows. They are the same as in
[yths.dot-files](https://github.com/yths/yths.dot-files), cut down to what a repository this
size needs. Drift from this guide is a documentation bug.

## Paths, Code and Lists

- Write `~/path` for paths in the home directory and absolute paths for system locations.
  Not `$HOME`, not `/home/<user>/`.
- Every fenced code block declares a language: `bash`, `python`, `ini`, `json`, or `text`
  for output and anything else.
- Bullets are `-`, nested by two spaces.
- `<angle-brackets>` mark a value the reader substitutes. Do not mix one with a concrete
  example in the same command.

## Terminology

| Term | Means |
|---|---|
| stream | A Redis stream this service writes. Its name is part of the contract. |
| measurement | One entry's single field: a JSON object, the payload a client reads. |
| job | A module under `jobs/`, named after the stream it writes. |
| client | Anything that reads the streams, e.g. the qtile bar in yths.dot-files. |
| hook | The pacman `PostTransaction` hook, not a git hook; say *pre-commit gate* for that. |

## README Scope

The README is a landing page for someone deciding whether to install this: what the project
is, the picture, the quick start and links to the rest. Its layout is the template of the
`repo-readme` skill in `.agents/skills/`, which `CONTRIBUTING.md` follows as well. It does not
echo the directory tree, list the streams, or explain anything that belongs in a document
below.

Its one picture, `docs/preview/streams.svg`, is drawn by `capture_preview.py`: the real
viewer over staged entries, never a capture of a desktop, whose streams hold its location
and its owner's money. The file is tracked because GitHub has to serve it, and nothing else
belongs in the directory.

## `docs/` Genres

| File | Genre | Voice |
|---|---|---|
| `install.md` | procedure: installing and configuring, step by step | imperative |
| `notes.md` | concepts: the stream contract and how the service fits together | declarative |
| `tips.md` | recipes: short pointers for one task each | imperative |
| `issues.md` | tracker: open work only; a closed item is deleted, git keeps it | terse |

At the root, `README.md` orients, `CONTRIBUTING.md` gets a change past the gate, and
`setup.toml` is the file a reader edits before installing.

## Stability

- Frame docs around long-lived concepts. The stream table in `notes.md` is the one place
  that enumerates streams, because it is the contract; nothing else repeats it.
- Code is authoritative. When a document and the code disagree, the document is wrong.
- Say why, in the present tense. When and how something changed belongs in the commit.
