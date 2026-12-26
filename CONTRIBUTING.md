# Contributing

Everything needed to make a change to this repository and have it accepted by its own
checks.

## Setup

```bash
yay -S ruff python-pytest
helper/hooks/enable
```

`helper/hooks/enable` arms the pre-commit gate for your clone. Git keeps hook configuration
out of version control on purpose — cloning a repository must never run code its author
chose — so a fresh clone starts with the gate off and nothing says so.

## The Gate

Three checks run on every commit and refuse it if any fails:

```bash
ruff check .                       # lint and type-annotation enforcement
pytest                             # the pure logic; see tests/README.md
python helper/gendocs.py           # regenerate the marker blocks in the docs
python helper/gendocs.py --check   # ...or just fail if they are stale
```

`gendocs.py` does more than regenerate: it refuses to run while a structural rule is broken —
a module under `jobs/` that nothing schedules, a job missing part of its contract, an import
with no Arch package recorded or no place in the `yay -S` line. The error names the offending
file and what to do about it.

The checks run against the working tree rather than the staged snapshot, because
`backend.service` runs `monitor.py` out of this tree: a clean tree is the property worth
defending, not a clean diff. `git commit --no-verify` bypasses them for one commit.

This is a git hook rather than a CI workflow by choice. The tree *is* what the service runs,
so the moment worth catching a broken one is before the commit, on the machine — not minutes
later in a hosted runner. It also keeps the checks runnable with nothing but a clone and
`ruff`.

Lint configuration lives in `pyproject.toml`, which holds tool configuration and nothing
else. Prefer fixing a finding to suppressing it; where a rule genuinely cannot be satisfied,
add a per-file entry under `[tool.ruff.lint.per-file-ignores]` with the reason, rather than
an inline `# noqa`.

## Restarting the Service

The unit runs the clone, so a change is live at the next restart and not before:

```bash
systemctl --user restart backend
journalctl --user -u backend -f
```

The pacman hook is the exception — it runs a root-owned copy, and picking up a change means
re-running the `install` commands in [docs/install.md](docs/install.md).

## Commits

[Conventional Commits](https://www.conventionalcommits.org): `type(scope): summary`, where
the scope is the component touched.

```text
fix(jobs/broadcast): treat a rejected password as OBS being unavailable
refactor(jobs): one module per stream
docs: generate the stream table from the jobs
```

Explain in the body why the change is right, not what the diff already shows.

That is also where a change's history belongs. A comment may say why the code is the way it
is — present tense, aimed at the reader who would otherwise undo it — but not when or how it
got that way. Git holds the chronology and cannot go stale; a docstring retelling it can, and
a module that narrates its own past grows a paragraph per fix.

## Renaming a Stream

A stream name is a contract with processes that are deployed separately from this one, so it
cannot be changed in one commit. Publish the new name here, leave the consumer reading the
old name as a fallback, and delete that fallback once every machine runs a backend that
publishes the new one. The `broadcast` entry in [docs/issues.md](docs/issues.md) is the
worked example.

## Where the Conventions Live

Each component documents its own, next to the code it governs:

| Adding a… | Read |
|---|---|
| stream | [jobs/README.md](jobs/README.md) |
| module two jobs share | [shared/README.md](shared/README.md) |
| tool or generator | [helper/README.md](helper/README.md) |
| test | [tests/README.md](tests/README.md) |
| document | [docs/style.md](docs/style.md) |
