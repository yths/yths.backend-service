# Contributing

Everything needed to make a change to this repository and have it accepted by its own
checks.

## Setup

The development packages are the `development` group in [setup.toml](setup.toml): `ruff`
and `python-pytest` for the gate, and `python-rich` for `redis_debug.py` and its tests.

```bash
./install.sh --dev
```

That installs them with the rest and arms the pre-commit gate. On a clone made only to edit,
without installing the service:

```bash
yay -S --needed ruff python-pytest python-rich
hooks/enable
```

`hooks/enable` is needed once per clone. Git keeps hook configuration out of version control
on purpose — cloning a repository must never run code its author chose — so a fresh clone
starts with the gate off and nothing says so.

## The Gate

Two checks run on every commit and refuse it if either fails:

```bash
ruff check .      # lint and type-annotation enforcement
pytest            # see tests/README.md
```

Both run against the working tree rather than the staged snapshot, because the service runs
from this tree. `git commit --no-verify` bypasses them for one commit.

Lint configuration lives in `pyproject.toml`, which holds tool configuration and nothing
else. Prefer fixing a finding to suppressing it; where a rule genuinely cannot be satisfied,
add a per-file entry under `[tool.ruff.lint.per-file-ignores]` with the reason, rather than
an inline `# noqa`.

## Layout

| Path | Holds |
|---|---|
| `monitor.py` | the entry point: reads configuration, schedules every job, runs until interrupted |
| `jobs/` | one module per Redis stream, named after it, each exposing `run` |
| `subprocess_safe.py`, `update_count.py`, `pacman_post_transaction.py` | the pacman hook and what it imports |
| `redis_debug.py` | a live terminal viewer for the streams |
| `backfill_portfolio.py`, `backfill_withings.py` | run by hand, once: put the past of a stream into it |
| `stream_rebuild.py` | what the backfill scripts share: writing a stream again with a past in it |
| `withings_login.py` | run by hand, once: signs the service in to a Withings account |
| `capture_preview.py`, `docs/preview/` | the README's picture and what draws it |
| `install.sh`, `setup.toml`, `backend.service`, `redis-updates.hook` | installation |

The three hook modules stay at the repository root and import each other by bare name,
because `install.sh` — and `bootstrap.sh` in yths.dot-files — copy them flat into
/usr/local/bin. Moving or renaming one breaks the hook on every machine that installs it.

## Adding a Stream

1. Add `jobs/<stream>.py` with a `run(r, ...)` that ends in `publish(r, "<stream>", ...)`.
   Keep the parsing in a pure function beside it, so a test can reach it without Redis.
2. Schedule it in `schedule_jobs` in `monitor.py`, through `every`, which also enters it in
   the `health` stream. Anything that can block — a subprocess, a socket — goes through
   `subprocess_safe.run` or carries its own timeout.
3. Document the payload in the stream table in [docs/notes.md](docs/notes.md). That table
   is the contract clients code against.
4. Add the packages it needs to [setup.toml](setup.toml), or to its optional list if the
   stream degrades without them.
5. Stage an entry for it in `capture_preview.py`, with invented values, and run that script:
   the README pictures every stream, and a test fails while one is missing.

Renaming a stream or a payload key breaks every client that reads it. Clients deploy
separately, so a rename lands on the client side first, with a fallback to the old name,
and here second.

## Commits

[Conventional Commits](https://www.conventionalcommits.org): `type(scope): summary`, where
the scope is the stream or component touched.

```text
fix(audio): handle pactl failures gracefully
feat(location): record whether the lookup went through the VPN
docs: one table for the stream contract
```

Explain in the body why the change is right, not what the diff already shows. A comment may
say why the code is the way it is, but not when or how it got that way: git holds the
chronology and cannot go stale.
