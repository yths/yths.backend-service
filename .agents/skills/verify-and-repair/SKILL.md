---
name: verify-and-repair
description: "Use after any change to code, config, schemas, dependencies or infrastructure: run the repository's quality gates against a baseline, check each acceptance criterion, repair simple failures and report the evidence."
---

# Verify and Repair

Phase: Verify. Input: the diff, the acceptance criteria from the plan, and the gate commands from the context brief. Output: evidence for the change report. This skill owns running the gates and proving each criterion.

A change is done when the repository's own gates pass and each criterion has a check that was run.

## 1. Gates

The gate is `just check`; quality-gates owns what is in it. Where a repository does not have it yet, use the Gates line of the context brief and report the gap. If there is no brief, run the tooling inventory in repository-context first. If the repository has no gates, say so in the report and fall back to: it builds or imports, plus one targeted check of the changed behavior.

## 2. Baseline

Before the first edit, run the gates on the untouched tree and record failures. Pre-existing failures are listed separately in the report: they are neither yours to fix silently nor yours to be blamed for.

## 3. What to run, by tier

| Tier | Run |
|---|---|
| T0 | Lint and format |
| T1 | Targeted tests, type check and lint on touched files, then the full suite once |
| T2 | Full suite and build; tests of the consumers listed under Blast radius in the brief; lockfile diff when dependencies changed |
| T3 | As T2, plus a dry run or plan output for schema and infrastructure changes, a reversibility check for migrations, and a written rollback path |

Run fast targeted checks while iterating and the full set once before reporting.

## 4. Check the criteria

For each acceptance criterion, run its named check and record the result. A criterion without an executed check is not met. For new behavior and for a bug fix, confirm that the test failed before the change and passes after it.

## 5. Repair

- Start from the actual output: the error, the stack trace, the diff.
- **Two attempts per failure.** If the cause is still unclear after the second, stop patching and run diagnose-and-debug.
- A check that passes on rerun without a code change is flaky. Report it as flaky, not as passed.
- A fix made here follows implement-minimal-change: the cause, not the symptom, and nothing outside scope.
- Re-run the full set after any repair.

## 6. When gates cannot pass

Stop and report when a gate fails for a reason outside the change (broken baseline, missing service, environment), or when passing it would require weakening a check. State what was run, what failed and what is needed.

## Adds to the change report

```
Outcome: <criterion> - met / not met
Evidence: <command> (source) - pass / fail / not run (reason)
Baseline: clean / <pre-existing failures>
Repairs: <n> - <one line each> | flaky: <list or none>
```
