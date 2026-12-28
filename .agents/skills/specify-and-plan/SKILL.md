---
name: specify-and-plan
description: "Use before building a T1 or larger feature, fix or refactor: state the objective, decide what to ask versus assume, bound the scope, write checkable acceptance criteria and slice the work into tasks."
---

# Specify and Plan

Phase: Specify. Input: the task, its tier and the context brief. Output: a plan. This skill owns acceptance criteria, scope and task order.

A plan prevents two failures: building the wrong thing, and building the right thing in an order that cannot be checked. Spend no more planning than those risks justify.

## Depth by tier

- **T1:** sections 1 and 4 only. A few lines.
- **T2:** all sections. Share the plan and proceed.
- **T3:** all sections, two approaches compared, and user approval before building.

## 1. State the request

Write the objective in one or two sentences in the user's terms: who needs what, and why. If you cannot, that is the first question to ask.

Shape it to the work:

- **Feature:** the new observable behavior, and what stays unchanged.
- **Bug:** steps to reproduce, expected versus actual, and a cause. If the cause is unknown, run diagnose-and-debug first.
- **Refactor:** the behavior that must not change, and how that will be shown.

Keep requirements (what must be true) apart from design (how). A requirement that names a library or class is usually a design choice: check whether the user asked for it.

## 2. Ask or assume

Apply the core rule: ask when a wrong guess is expensive to undo or leads to a visibly different product; otherwise assume and record it.

- Ask in one batch, at most four questions, each with options and a recommended default.
- Never ask what the repository can answer.
- If the user is unavailable, take the most reversible reading, record it at the top of the plan, and stop before any irreversible step.
- Requirements come from the user or the repository. Do not invent a business rule; ask.

## 3. Scope

- **In scope:** the smallest set of changes that meets the objective.
- **Non-goals:** adjacent things a reader might expect and will not get.
- **Quality attributes:** run this list and keep only what the change can affect: performance, security and permissions, backward compatibility, data migration, concurrency, error handling, observability, accessibility. Each kept item becomes a criterion or a stated risk.

## 4. Acceptance criteria

```
AC1: Given <state>, when <action>, then <observable result>
     Check: <test, command or manual step>
```

- At least one failure or edge case per feature.
- One non-regression criterion: existing behavior that must still hold.
- A criterion with no possible check is a wish: rewrite it or move it to risks.

These criteria are what verify-and-repair checks and what review-and-challenge reviews against.

## 5. Approach and tasks

**Approach.** At T3, and at T2 when the choice is not obvious, name two workable approaches with the trade-off in a line each, and the one chosen. Default to the one that changes least and follows existing patterns. A decision with lasting consequences gets a decision record (see consolidate-knowledge).

**Tasks.** Each task:

- delivers something checkable and leaves the build and tests passing,
- names the files it touches and the criteria it advances,
- is small enough to review as one diff.

Order by risk: the task most likely to invalidate the plan goes first, as a short spike if needed. Irreversible steps go last and are flagged for confirmation.

## 6. Replanning

Replan when a criterion proves uncheckable, an assumption is proven false, a task grows well past its estimate, or the blast radius is wider than the brief said. Update the plan, re-check the tier, and tell the user what changed and why.

## Plan format

```
Objective: <one or two sentences>
Type: feature / bug / refactor | Tier: <T1-T3>
Scope: <in> | Non-goals: <out>
Assumptions: <list, each with what happens if wrong>
Open questions: <list or none>
Acceptance criteria: AC1..n, each with its check
Approach: <chosen> over <alternative> because <reason>
Tasks: T1..n - <files> - <criteria advanced>
Irreversible steps: <list or none>
```

T1 uses Objective, Assumptions and Acceptance criteria only. For T3 or multi-session work, the plan lives in the state file (see manage-execution-state).
