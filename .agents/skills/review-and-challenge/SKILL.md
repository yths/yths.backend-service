---
name: review-and-challenge
description: "Use to review a finished, verified change before acceptance (tier T2 and up): check it against the acceptance criteria, hunt for defects and omissions, test whether the tests would catch a wrong implementation, and return a verdict."
---

# Review and Challenge

Phase: Review. Input: the plan with its acceptance criteria, the diff, and the repository. Output: findings and a verdict. This skill owns independent judgment of the change.

The reviewer's job is to find how the change is wrong before a user does. A review that finds nothing after a real attempt is a valid result; invented findings are not. The reviewer reports and does not edit the code: fixes go back to the author.

## 1. Who reviews, with what

- **T2:** a fresh-context agent where available; otherwise a self-review, labeled as such in the report.
- **T3:** an independent reviewer is required: a fresh-context agent (see orchestrate-and-delegate) or a person. Consider one reviewer per concern: correctness, security, tests.
- **Inputs:** the criteria, the diff and the repository. Not the author's explanation of why it is correct; read that only after forming your own view.

Review a very large diff commit by commit. If it cannot be reviewed in pieces, that is the first finding.

## 2. Passes, in order

**Pass 1: Does it do what was asked?** Walk each acceptance criterion to the code and test that satisfy it. Look for requested things missing and unrequested things added. Compare the change report with the diff: claims the diff does not back are findings.

**Pass 2: Is it correct?** Read the changed code with its surroundings and callers.

- **Boundaries:** empty, one, many, maximum; zero and negative; missing; duplicate; very long or unusual input.
- **Error paths:** each call failing, timing out or returning partial data. Swallowed errors, unreleased resources, half-written state.
- **State and ordering:** retries, out-of-order events, concurrent callers, stale caches, time zones.
- **Contracts:** signatures, defaults, return shapes, error types. Does every caller still hold?
- **Data:** migrations reversible, existing records still valid, large tables.
- **Security:** if the diff is security-relevant, apply the check table in secure-by-design.

**Pass 3: What is missing?** What should have changed and did not: other callers of the same pattern, tests for failure cases, migration, configuration, permissions, documentation, removal of dead code.

**Pass 4: Would the tests catch a wrong implementation?** For each new test, ask whether it would fail if the code were subtly wrong; where practical, break the code on purpose and run it. Look for empty assertions, expected values copied from output, mocks replacing the thing under test, and tests deleted, skipped or loosened in this diff.

**Pass 5: Design and operations.** Only what has consequences: a second way of doing something the repo already does, complexity the task does not need (see the list in implement-minimal-change), unsafe rollout or rollback, failures invisible to operators.

**In any pass, look for generated-code shortcuts:** stubs and placeholders, values hard-coded to pass a specific test, broad catch blocks, calls to functions or options that do not exist in the library version used, comments describing behavior the code lacks.

## 3. Verify every finding

- **Confirmed:** reproduced by running the code or a failing test, or traced end to end with concrete values.
- **Plausible:** a concrete failure scenario you could not run. Report as a hypothesis with what would confirm it.
- **Unsubstantiated:** drop it.

Check that the problem is not already handled by a caller, framework or validation layer. Pre-existing problems the change did not introduce are reported separately and never block.

## 4. Findings

```
[severity] [confirmed | plausible] <path>:<line>
Problem: <one sentence>
Failure scenario: <concrete input or state> -> <wrong result>
Evidence: <repro command, failing test or trace>
Suggested fix: <direction, not a rewrite>
```

- **Blocking:** wrong results, data loss, security exposure, broken contract, unmet criterion, unsafe rollback. Must be confirmed, or plausible with high impact.
- **Should fix:** a real defect in an unlikely path, a missing test that matters, complexity that will cost maintenance.
- **Note:** optional. Use sparingly.

Not findings: formatting, naming taste, anything the repo's linter accepts. A documented repo convention that the change violates is a finding. Most severe first.

## 5. Verdict

Exactly one: **Accept**, **Accept with follow-ups**, **Changes required** (at least one blocker), or **Cannot assess** (say what is needed). State what you did not review or could not run.

## 6. After fixes

- Re-review only the fix and what it touches. Confirm each blocker by re-running its reproduction.
- Check the fix did not weaken a test or hide the symptom.
- **At most two rounds.** If blockers remain, escalate to the user with the open findings and both positions. Evidence decides disagreements; without evidence, the user does.

## Adds to the change report

```
Review: <verdict> - reviewer independent / self - passes <n>, ran <commands>
Findings: <blocking n, should-fix n>, resolved <n>, open <list>
Not reviewed: <list or none>
```
