# Contributing to Backend Service

Bug fixes and documentation are welcome as pull requests. Open an [issue](../../issues)
before you start on a larger change, and before renaming a stream or a payload key: clients
deploy separately and read both.

## Set up

Requires: [just](https://just.systems/) and [uv](https://docs.astral.sh/uv/). The dev
container in `.devcontainer/` has both. On Arch Linux, `./install.sh --dev` installs them
with the service, or `sudo pacman -S --needed just uv` without it.

```bash
just sync
hooks/enable
just test
```

`hooks/enable` arms the pre-commit gate, once per clone; Git never does that by itself.

`just sync` creates `.venv` for the checks. The service does not use it: it runs under the
system Python with the packages in [setup.toml](setup.toml).

## Checks

Run these before you open a pull request. The pre-commit gate runs the same ones.

```bash
just check
```

`just fix` applies safe lint fixes and formats the code. `just --list` shows every command.

Prefer fixing a finding to suppressing it. Where a rule cannot be satisfied, agree on the
exception first, then add it for that one file in `pyproject.toml`, with the reason.

## Make a change

1. Create a short-lived branch from `main`, named like `feat/export-csv`.
2. Keep to one concern. Write the test first, see it fail with `just red <test>`, then write
   the code.
3. Update the documentation that the change makes wrong.
4. Commit with [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/), with
   the stream or component as the scope: `fix(audio): handle pactl failures gracefully`. Mark
   a breaking change with `!` and a `BREAKING CHANGE:` footer. Say in the body why the change
   is right. A comment says why the code is the way it is, never when or how it got that way.
5. Open a pull request. Say what changed and why, how you tested it, and what could go wrong.
   A maintainer merges it with a merge commit.

## Releases

The service is installed from `main`, so `main` always has to work. Releases are tags on it
and follow [Semantic Versioning](https://semver.org/). A maintainer creates them.

## More

- [Add a stream](docs/tips.md#add-a-stream)
- [What each file holds](docs/notes.md#layout)
- [What the tests cover](tests/README.md)
- [How the documents are written](docs/style.md)
- [Instructions for coding agents](AGENTS.md)
