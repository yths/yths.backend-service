---
name: orchestrate-and-delegate
description: "Use when a task might benefit from subagents or parallel work: decide whether delegation pays, split work into non-overlapping packages, brief each agent fully, check what comes back and integrate one package at a time."
---

# Orchestrate and Delegate

Conditional skill. Input: the plan and its tasks. Output: integrated, verified work packages. This skill owns the decision to delegate, the brief and the integration. The orchestrator keeps the plan, the design decisions and the final synthesis.

A delegated agent starts with none of your context and returns a summary. That costs a briefing, a cold start, several times the tokens and a checking pass. The default is to do the work yourself.

## 1. Should this be delegated?

Yes, when one holds:

- **Broad read-only search:** you need the conclusion of a sweep over many files or sources, not their contents.
- **Independent packages:** pieces that touch different files, share no undecided interface, and are each long enough for parallelism to save real time.
- **Independent check:** the review that review-and-challenge requires at T3.

No, when:

- The task is small or you already hold the context.
- The objective is still ambiguous. A subagent will guess, unseen.
- Each step depends on the previous result.
- The pieces would edit the same files or rest on an undecided design.
- It is the understanding, the design or the synthesis.

## 2. Split the work

1. List the packages with what each reads and writes.
2. Order by dependency.
3. **Fix shared interfaces first.** Decide every signature, schema or format where packages meet, write it down, and give it to both sides.
4. One writer per file at a time. Lockfiles, central config, route tables and migrations are edited by the orchestrator at integration.
5. If packages cannot be made disjoint, run them in sequence.

## 3. Isolate

- **Read-only agents:** no isolation needed.
- **Parallel writers:** a separate git worktree each, under `.worktrees/` in the repository, on its own branch. Make sure Git ignores that directory. A worktree works only where it was created, in the container or on the host.
- **No isolation available:** writers run in sequence.

## 4. Limits

- Three or four agents at once.
- One level deep: delegated agents do not delegate further unless told to, with a limit.
- One retry per package with an improved brief; then do it yourself or escalate.
- Every agent gets a stopping condition.
- Use a cheaper model for mechanical packages when the harness allows.

## 5. The brief

The brief is everything the agent knows.

```
Goal: <what, and what it is for>
Tier and skills: <tier; which phase skills apply>
Context: <relevant lines of the context brief, decisions made, the agreed interface>
Scope: may read <paths>; may write <paths>; must not touch <paths>
Done when: <acceptance criteria and their check commands>
Known pitfalls: <dead ends, traps>
Stop and report if: <blocked, scope too small, budget reached>
Return: <format below>
```

- State the purpose, the user's own words where they matter, and every constraint the user set.
- Include the core rules from engineering-workflow if the agent will not load that skill.
- One deliverable per agent.

## 6. The return

```
Status: done / partial / blocked
Result: <answer or what changed>
Evidence: <commands with outcomes, paths and lines, commit or branch>
Verified vs inferred: <which is which>
Not done / open: <list>
Outside scope but noticed: <list>
```

Conclusions with references, not file dumps. Subagents usually cannot be watched mid-run: if a checkpoint is needed, split the package into phases and review between them.

## 7. Accept nothing on a claim

- Read the actual diff and confirm it stayed in its write scope.
- Run verify-and-repair yourself on what came back. A subagent's passing tests count as not run until you have run them.
- Spot-check the references your decisions rest on.
- Look for substitutions: a stub, a weakened test, an easier problem solved.
- If a return is incomplete, send a specific follow-up to the same agent while it still has context.

## 8. Integrate

- Merge one package at a time in dependency order, running the gates after each.
- Make the shared-file edits at this stage.
- Resolve conflicts from the agreed interface and the acceptance criteria.
- After the last package, run the full gates and the acceptance criteria on the combined result.
- Remove worktrees and branches no longer needed.

Keep the package list and status in the state file (see manage-execution-state). Subagents never edit it.

## 9. When it goes wrong

- **Blocked agent:** fix the brief, retry once.
- **Wrong or shallow twice:** do it yourself or re-split.
- **Agents contradict each other:** check the primary evidence yourself.
- **Scopes overlap after all:** stop parallel work, integrate what is finished, continue in sequence.
- **Budget spent:** stop and report what is done and what is not.

## Adds to the change report

```
Delegated: <package> -> <agent> - <why it paid> | retries <n>
Checked by orchestrator: <evidence per package>
Integration: <merge order>, gates after each, final result
```
