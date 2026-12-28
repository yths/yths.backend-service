---
name: implement-minimal-change
description: "Use when writing the code for a change in an existing codebase: pick the least-complexity solution, add nothing unrequested, change contracts safely, write the tests with the change and keep the diff reviewable."
---

# Implement Minimal Change

Phase: Build. Input: the plan and context brief (at T0, the request). Output: commits ready for verify-and-repair. This skill owns solution choice, scope of the diff, tests written with the change, and commit shape.

Before the first edit, have verify-and-repair record the baseline.

## What minimal means

The least new complexity a future reader must carry, not the fewest changed lines.

- A small patch that duplicates logic or special-cases a symptom is not minimal.
- A cleaner rewrite that touches code the task does not need is not minimal either.

Test: could a reviewer who knows the codebase predict this diff from the task? Surprise is the cost to minimize.

## Choosing the solution

Stop at the first that works:

1. Configuration or data change, no code.
2. Call or extend what already exists (see Reuse in the context brief).
3. Add code following the nearest existing pattern (see Precedent in the brief).
4. Introduce a new pattern, with a stated reason the existing ones do not fit. This raises the change to T2.

If the change is only clean after restructuring nearby code, do the restructuring as a separate behavior-preserving commit first.

## Do not add what was not asked for

Each of these needs an explicit request or an acceptance criterion:

- **Abstractions:** no interface, base class or generic parameter for a single use. Extract on the third occurrence.
- **Options:** no new flags, settings or parameters for unrequested cases.
- **Defensive code:** no handling for states that cannot occur, no broad catch blocks, no silent fallbacks. Validate at system boundaries; trust internal callers.
- **Compatibility shims:** no kept-alive old paths or aliases unless a real consumer needs them.
- **Optimizations:** none without a measurement (see measure-and-optimize).
- **Extras:** no new docs files, example scripts, logging, or comments that restate the code.
- **Drive-by edits:** no reformatting, import reordering or renames in lines the task does not touch.

Remove what the change makes dead: unused functions, imports, flags, and tests for deleted behavior.

## Dependencies

Add one only when the standard library and existing dependencies cannot do the job in reasonable code. A new dependency raises the change to T2 and must pass the vetting in secure-by-design.

## Contracts

A contract is anything a caller, service, stored record or user depends on: signatures, schemas, wire formats, config keys, flags, error codes, ordering guarantees.

- Default: do not change them.
- When the task requires it, use expand, migrate, contract: add the new form beside the old, move consumers, remove the old form as a separate step. Each step leaves the system working.
- With consumers outside the repository, stop after the expand step and flag the rest.
- Never change a contract's meaning while keeping its name and shape.

## Tests

- Test first, for features and bug fixes: write the test, run it with `just red <test>` and read that it fails for the expected reason, then write the code and run `just green <test>`. If the test imports code that does not exist yet, add a stub without behavior first: a file that does not load is not a failing test. A feature gets a test per acceptance criterion.
- Commit the test together with the code that makes it pass, so that every commit passes the gate. The change report shows the failure.
- A refactor starts from tests that pass and cover the behavior. Add missing ones first, as a commit of their own.
- Test behavior through the public interface, including the failure case. Do not assert on implementation details.
- Do not restructure existing tests beyond what the behavior change requires.

## Shape of the diff

- One logical change per commit, each leaving the build passing. The message format is in deliver-change.
- Order: preparatory refactor, then the change with its tests, then cleanup.
- Destructive or one-way steps go in their own commit, last, flagged.
- When two solutions are otherwise equal, take the one that is easier to undo.
- Before handing off, read the full diff and account for every hunk. Revert anything you cannot tie to the task.

## Stop and ask

- The smallest correct change still breaks a contract.
- The task needs a new pattern or dependency the plan did not anticipate.
- The right fix is clearly larger than the request. Offer both the narrow fix and the proper one.

## Adds to the change report

```
Red: <test> - <the failure seen before the change>
Changes: <approach, by ladder step> - reused <component> - contracts unchanged / changed via <step>
Dependencies added: none / <name> - <why needed>
Deliberately left out: <noticed but not done>
```
