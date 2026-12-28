---
name: diagnose-and-debug
description: "Use when behavior is unexpected and the cause is unknown: a failing or flaky test, runtime error, wrong data, or a failure that survived two repair attempts. Reproduce, narrow by search, prove the root cause, then hand off the fix."
---

# Diagnose and Debug

Conditional skill. Input: a symptom, or a failure handed over by verify-and-repair. Output: a proven root cause and a minimized reproduction. This skill owns finding causes; the fix is written with implement-minimal-change and checked with verify-and-repair.

Debugging is a search problem. Mechanical narrowing finds causes faster than reasoning about what might be wrong, so use it first and use hypotheses to choose where to search next. No fix until the cause is proven.

## 1. Read what is there

- Read the whole error: message, full stack trace, and the first error in the log, since later ones are often consequences.
- State expected and observed in one line each. If you cannot state the expected behavior, find what defines it before continuing.

## 2. Rule out cheap causes

- Stale build, cache or generated files: clean and rebuild.
- Wrong branch, uncommitted changes, dependency versions that differ from the lockfile.
- Environment: missing variable, wrong config, different runtime version, clock or locale.
- Does it fail on an untouched checkout of the main branch? If so, it is not your change.

## 3. Reproduce

Get a command that fails on demand, then shrink it to the smallest input, fewest steps and shortest runtime that still fail.

If it will not reproduce: close the differences between the failing environment and yours one at a time, or add targeted logging at the suspected boundary and wait for the next occurrence. Say that the cause is unconfirmed, and do not label a guess as a fix.

## 4. Narrow by type of failure

| Failure | Fastest route |
|---|---|
| Worked before, broken now | `git bisect` between a good and a bad commit, automated with the repro. Diff the lockfiles too |
| Works in one place, fails in another | Diff the two: environment, config, data, versions. Halve the differences |
| Fails on some inputs | Minimize the input by halves |
| Flaky | Loop it to measure the rate. Vary one factor: order, parallelism, seed, time, network. Suspect shared state and timing |
| Wrong value or corrupt data | Trace backward from where it is wrong to where it was first wrong, checking each boundary |
| Crash or exception | Start at the deepest frame in your own code and inspect actual state there |
| Slow | Confirm with one measurement, then switch to measure-and-optimize |

When no row fits, bisect the execution path: check state at the midpoint between good input and bad output, and repeat on the faulty half.

## 5. Hypotheses, when search runs out

```
H1: <cause> - predicts <observable> - test: <experiment> - result: confirmed / refuted
```

- Rank by likelihood times cheapness of the test.
- Each experiment must be able to fail, and changes one thing.
- A refuted hypothesis stays refuted unless new evidence appears.
- Experimental edits to production code are reverted before the next step.

## 6. Prove the root cause

Confirmed only when all three hold:

1. **Toggle:** the failure appears and disappears when that one thing changes.
2. **Coverage:** it explains every symptom. An unexplained symptom means a second cause or a wrong one.
3. **Mechanism:** you can state the chain from cause to symptom, each step observed.

Then ask why the defect was possible (missing validation, wrong assumption, absent test) and name the level at which it should be fixed.

## 7. Hand off

- Fix at the origin of the fault, not where it surfaces, using implement-minimal-change (regression test first).
- Search for the same pattern elsewhere and report the siblings.
- Remove all diagnostic logging, flags and temporary scripts.
- A trap that cost real time is a candidate for consolidate-knowledge.

## Budget

- Three refuted hypotheses in a row, or about 30 minutes without narrowing the search: change method, or question the expected behavior itself.
- Two changes of method without progress: escalate with the repro, the log and what was ruled out.

## Adds to the change report

```
Symptom: expected <x>, observed <y> | Repro: <command> (rate)
Root cause: <mechanism> at <path:line> - toggle shown by <evidence>
Ruled out: <list> | Siblings: <found / none>
```
