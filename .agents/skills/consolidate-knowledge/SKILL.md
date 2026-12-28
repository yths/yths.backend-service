---
name: consolidate-knowledge
description: "Use after a verified change, an architectural decision, a resolved defect or a hard-won repository discovery: fix documentation the change made stale, decide whether anything new is worth recording, and put it in the right home."
---

# Consolidate Knowledge

Phase: Record. Input: a verified change, plus decisions and dead ends from the state file if there is one. Output: documentation edits in the same change. This skill owns durable knowledge: what is recorded, where, and in what form, including additions to the repo's instruction file.

Most changes need nothing beyond a good commit message. Every recorded line costs readers attention and goes stale. The default answer is to add nothing.

## Depth by tier

- **T1:** section 1 only.
- **T2, T3:** all sections. A T3 decision between real alternatives gets a decision record.

## 1. Fix what the change made false

Search for statements the change invalidated: README, docs, comments near the edit, examples, configuration references, the instruction file, runbooks. Update or delete them in the same change. This is required even when nothing new is recorded.

## 2. Is it worth recording?

Only if all hold:

- **Verified:** run or read, not inferred.
- **Not obvious from the code.**
- **Will matter again** on an unrelated future task.
- **Not already recorded,** including under other wording.

Candidates: why a decision was made and what was rejected, a non-obvious constraint, a trap that cost real time, an undiscoverable command, an operational consequence. Not candidates: what the code does, how you got there, anything specific to this one task.

## 3. Prefer enforcement to prose

1. A test that fails when the invariant breaks.
2. A lint rule, type or schema constraint, or assertion.
3. A script or task-runner target.
4. An error message that says what to do.
5. Prose.

## 4. The right home

Use the documentation homes recorded in the context brief, in their existing format. Do not create a new documentation structure unasked.

| Knowledge | Home |
|---|---|
| Why this line is the way it is | Code comment at that spot |
| What changed and why | Commit message and pull request description (see deliver-change) |
| A decision between real alternatives | Decision record |
| How to use an interface or feature | Existing user or API docs |
| How to install and get a first result | README, as a landing page (see repo-readme) |
| How to build, test, release or contribute | Contributor guide or docs, linked from the README |
| What operators must do or watch | Runbook |
| A user-visible or breaking change | Changelog and migration notes |
| A convention or trap agents keep hitting | The repo's instruction file |
| A follow-up, gap or unresolved risk | Issue tracker |

One authoritative place per fact; link from elsewhere.

## 5. Formats

**Decision record,** if the repo has no template:

```
# <number>. <decision>
Date: <date> | Status: accepted / superseded by <n>
Context: <problem and constraints>
Decision: <what was chosen>
Alternatives: <option> - <why not>
Consequences: <easier, harder, what to watch>
```

Never edit an accepted record to change its decision; write a new one and mark the old one superseded.

**Instruction-file entry:** one imperative line with the path it concerns.

```
- Run migrations with `make migrate`, not the raw tool: it sets the schema path (scripts/migrate.sh).
```

**Trap:** symptom, cause, fix, in one to three lines, next to the code or command.

## 6. Keep the instruction file small

- Add only what applies to most work in its scope; area-specific notes go in that directory's instruction file or a linked doc.
- When adding a line, look for one to remove or merge.
- If the file is growing long, propose a pruning pass.

## 7. Scope of a finding

- Record at the narrowest scope that fits: file, module, then repository.
- Label repo-specific conventions as such.
- Never turn one observation into team policy. Propose it to the owners.

## 8. Verify and propose

- Run every documented command and snippet as written.
- Confirm every path, symbol, flag and link exists.
- Reread as someone without this session's context.
- Put documentation edits in the same reviewable change, or a clearly separate commit. For shared files, say in the report what was added and why.

## Adds to the change report

```
Docs: made stale and fixed <path> | recorded <knowledge> -> <home> (test / rule / script / prose)
Decision records: <n> | Instruction file: +<n> / -<n> lines
Deliberately not recorded: <item> - <reason>
```
