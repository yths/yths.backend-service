---
name: manage-execution-state
description: "Use for T3 work and any work that will outlast one context window or pass to another agent or session: keep one resumable state file holding the brief, plan and progress, checkpoint in git, and validate state on resume."
---

# Manage Execution State

Conditional skill. Input: the context brief and plan. Output: a state file and git checkpoints. This skill owns task state and resumption. Durable repository knowledge belongs to consolidate-knowledge.

The test: a fresh agent with no memory of this session reads one file, runs one or two commands, and continues correctly within a few minutes.

Skip this for work that fits comfortably in one session below T3.

## Three kinds of state, three homes

| Kind | Home | Lifetime |
|---|---|---|
| Code progress | Git commits on a task branch | Permanent |
| Task state: brief, plan, decisions, next step | One state file per task | Until the task is done |
| Durable repo knowledge | The repo's instruction file and docs, via consolidate-knowledge | Until the code changes |

If the harness has its own task list, memory or checkpoints, use them for what they cover and keep the state file for the rest. Never keep two copies of the same thing.

## Where the file lives

1. The repo's existing convention, as recorded in the context brief.
2. Otherwise `.agent/state/<task-slug>.md`.
3. Ask once whether to commit or ignore it. Default: not committed on shared branches.

One task, one file, one writer. With several agents, only the orchestrator edits it (see orchestrate-and-delegate).

## State file format

Under about 100 lines. The brief and plan are embedded, not copied elsewhere.

```
# <task>
Updated: <date time> | Tier: <T> | Branch: <name> | Last commit: <sha>

## Context brief
<from repository-context>

## Plan
<from specify-and-plan; acceptance criteria and tasks as checkboxes, done tasks with their commit>

## Next step
<the exact next action, startable without rereading anything>

## Decisions
- <decision> - because <reason> - <date>

## Verification
- <command> - pass / fail at <sha>

## Open issues and blockers
- <issue> - <what is needed>

## Dead ends
- <approach tried> - <why it failed>
```

- **Pointers, not payloads.** Record the command, path, line and commit, not pasted output. If an output cannot be regenerated, save it beside the state file and link it.
- **Decisions carry their reason,** or the next agent will relitigate them.
- **Dead ends are state.** They prevent repeats.
- Assumptions stay in the plan's Assumptions list until confirmed. They are never silently upgraded to facts.

## When to write

You may get no warning before context is lost, so write as you go:

- after each completed task, with a commit
- after a decision that changes the plan
- when a blocker or dead end is found
- before a long-running or risky operation
- before handing off or stopping

Update **Next step** last, every time. If the harness has hooks before compaction or at session end, use one to force the write.

## Checkpoint in git

- Commit wherever the build and tests pass, and record the commit in the state file.
- Do not leave meaningful work uncommitted across a handoff. Commit it to the task branch marked as work in progress, or stash it and note the stash.

## Resuming

State is a claim about the past:

1. Read the state file.
2. Compare its commit and branch with `git status` and `git log`. If the code has moved, review what changed since.
3. Re-run the recorded verification commands. A recorded pass is not a current pass.
4. Spot-check the paths and symbols the next step depends on.
5. Correct the file where it disagrees with the repository.
6. Continue from Next step.

If file and repository disagree in a way you cannot explain, stop and ask.

## Handing off

The state file plus three lines: what is done, what is next, and what the receiver must not do.

## Closing out

- Tick off each acceptance criterion with the commit where it was verified.
- Pass decisions, traps and findings worth keeping to consolidate-knowledge.
- Move unresolved issues to the team's tracker.
- Delete or archive the state file per the repo's convention. A stale state file misleads more than a missing one.
