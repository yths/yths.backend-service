---
name: repository-context
description: "Use before changing code in an unfamiliar repository or area (tier T1 and up): find the rules, edit location, precedent, blast radius, tests and tooling commands, and record them in a context brief for later phases."
---

# Repository Context

Phase: Understand. Input: the task and its tier from engineering-workflow. Output: a context brief.

This skill owns discovery of what the repository already has. Later skills read the brief and do not rediscover.

Exploration is read-only. Early edits anchor you to a first guess.

## Depth by tier

- **T1:** questions 1, 2 and 5, plus the quality-gate commands.
- **T2:** all five questions and the full tooling inventory.
- **T3:** as T2, plus ownership (`CODEOWNERS`) and recent history of the area.

Skip when a brief for this area already exists in the session and nothing has changed.

## 1. Five questions

**1. What rules apply?** Read instruction files from the repo root down to the directory you will edit (`AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `README`, decision records). The nearest file wins. Note generated, vendored and lockfile paths: they change through their generator, not by hand.

**2. Where does the change go?** Start from something concrete: an error string, route, flag, label or failing test name. Search for it and follow definitions inward. Read manifests and the top-level layout for the stack; do not read source trees front to back.

**3. How was something similar done before?** Find the most recent change of the same kind and read its full diff, including the tests and config it touched (`git log --oneline -- <path>`, `git log -S '<symbol>'`). It is the most reliable source of conventions and shows which files a change of this kind must touch.

**4. What breaks if this changes?** For each symbol, schema or interface you expect to change, list its consumers. Prefer semantic tools (language-server references, `ast-grep`) to text search. With text search only, also check dynamic uses: strings, reflection, config, templates, other services. Note existing helpers that can be reused.

**5. Which tests cover it?** Locate the tests and fixtures for the code path. If none cover it, record that as a risk.

## 2. Tooling inventory

Find the commands the repository already uses. Look in CI config first (it is what must pass), then task runners (`Makefile`, `justfile`, `package.json` scripts, `pyproject.toml`, and similar), pre-commit config, then contributor docs. Prefer the repo's wrapper command to the raw tool.

Record, or write none:

- **Quality gates:** build, tests, type check, lint, format.
- **Security tooling:** secret scan, static analysis, dependency audit.
- **Benchmarks:** harness or load test.
- **Documentation homes:** docs folder, decision records, changelog, runbooks.
- **Delivery conventions:** pull request template, required checks. Also any commit format a check enforces and how releases are made, if they differ from deliver-change.
- **State convention:** existing plan or state files.

## 3. Keep context small

- Read excerpts around a match, not whole files, unless the file is an edit target.
- For broad sweeps, use a read-only subagent when available and ask for conclusions with file references (see orchestrate-and-delegate).
- Use `git blame` and history only when code looks wrong or surprising, to learn whether it is deliberate.

## 4. Stop rule

Stop when every question in scope has an answer with a file reference, or is marked unknown with a reason. Resume only if a new dependency changes the answer to question 2 or 4. If two rounds of searching leave a question open, ask the user.

## Context brief

Under about 30 lines.

```
Task: <one sentence> | Tier: <T1-T3>
Rules: <instruction> (path)
Edit targets: <path:symbol> - <why>
Precedent: <commit or pull request> - <what to mirror>
Reuse: <existing helper> (path)
Blast radius: <consumer> (path) - <effect>
Tests: <path>; gaps: <list or none>
Gates: <command> (source)
Other tooling: security <cmd>, benchmark <cmd>, docs <paths>, delivery <conventions>
Inferred, not verified: <list or none>
Open questions: <list or none>
```
