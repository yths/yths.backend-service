---
name: deliver-change
description: "Use when asked to commit, push, open a pull request, merge or release a verified change: apply the commit, version and release conventions, write the description from the change report, follow CI, and plan rollout and rollback for risky changes."
---

# Deliver Change

Phase: Deliver. Input: a verified change and its change report. Output: commits, a pull request, and for T3 a rollout and rollback plan. This skill owns everything between a verified working tree and a change that is running safely.

Do only the delivery steps the user asked for. Committing is not permission to push; pushing is not permission to merge; merging is not permission to deploy. Each outward step needs its own request or a standing instruction in the repo.

## 1. Conventions

These conventions are the same in every repository, also where its history looks different: Conventional Commits and branch names (section 2), merge commits (section 5), Semantic Versioning, and releases as tags on the default branch (section 6). They apply from the next commit on. Never rewrite history, rename tags or delete a branch to make the past fit.

For everything else use the conventions recorded in the context brief. If there is no brief, read them from the repository: the pull request template, the contributor guide, and CI config for required checks. Follow what is there.

Stop and ask when a check enforces another commit format or merge method, or when the repository releases another way, such as from a permanent `release` branch. Propose the migration; do not disable the check or mix two ways of releasing.

## 2. Commits

- Keep the commit shape from implement-minimal-change: one logical change each, build passing at each.
- Subject: `<type>(<scope>): <summary>`. The scope is optional and names the part affected. The summary is imperative, specific and without a full stop: `fix(cache): prevent stale preview reuse`.
- Type: `feat` a new capability, `fix` a defect, `docs`, `refactor` no behavior change, `perf`, `test`, `build` build system or dependencies, `ci`, `style` formatting only, `revert`, `chore` for the rest. Take the narrowest that fits.
- Breaking change, with any type: `!` before the colon, and a footer `BREAKING CHANGE: <what breaks and what to do>`.
- Body: why, and anything a reader cannot see from the diff. Reference the issue if there is one.
- Check the staged files before committing. No secrets, local config, build output, state files or debug leftovers.
- Work on a short-lived branch from the default branch, never directly on the default branch, unless the repo says otherwise. Name it `<type>/<short-kebab-description>`, with a commit type: `feat/export-csv`.
- Do not rewrite published history or force-push a shared branch unasked.

## 3. Pull request

Write the description from the change report, not from memory:

```
What: <the change in one or two sentences>
Why: <the objective>
How verified: <commands and results; what was not run>
Review guidance: <where to look first, the risky part, what is mechanical>
Risks and rollback: <what could go wrong, how to undo>
Follow-ups: <out-of-scope findings and open issues>
```

- Give it a title in the commit format of section 2, with the type that decides the version.
- Keep it small enough to review. If it is not, split along the commit boundaries.
- State plainly anything unverified or assumed. A reviewer should not discover it.
- Use a draft pull request while checks are still running or work remains.

## 4. After pushing

- Watch CI to completion. A change is not delivered while checks are red or pending.
- CI failure: read the log and handle it with verify-and-repair. CI is the authority when it disagrees with a local run; find out why they differ.
- Do not re-run a failed check hoping it passes. A check that passes on retry is flaky: report it.
- Review comments: answer each one, with a fix or a reason. Fixes go through the same build and verify steps. Do not mark a comment resolved on the reviewer's behalf.

## 5. Merge

- **A person merges.** Report the branch as ready; do not merge it, also not locally, unless the user asks for this merge and the environment allows it.
- **With a merge commit:** `git merge --no-ff`, or "Create a merge commit" on GitHub. No squash or rebase merge: the single commits decide the next version.
- **The gate passes on the branch right before the merge,** with the default branch merged in: `just check`, or `just check-all` where the repository has it.
- Delete the branch after the merge.

## 6. Versions and releases

The default branch is the only long-lived line. A release is an annotated tag `vMAJOR.MINOR.PATCH` on a commit of that branch whose checks have passed.

| Since the last tag | Next version |
|---|---|
| A breaking change | MAJOR; before 1.0.0, MINOR |
| A `feat`, or something public marked as deprecated | MINOR |
| A `fix`, a `perf`, or a `revert` of something released | PATCH |
| Anything else only | No release needed |

The highest row that applies decides. A `revert` that takes a released feature away is a breaking change. Without a version tag, continue from the last released version (manifest, registry or changelog); start at `v0.1.0` only if nothing was released. A dependency update that users must receive counts as a `fix`.

- **Keep the default branch releasable.** Unfinished work stays on its branch or behind a flag that is off.
- **Urgent fix:** the same path, only faster: a branch from the default branch, the smallest fix, review, merge, and a tag by the table above. No release or hotfix branches.
- **Never move or reuse a published tag.** Correct a bad release with a new one.
- **A person creates the tag,** unless the user asks you to and the environment allows it. Otherwise propose the version with the commits that decide it, and the release notes: changes, migration steps, known risks.

## 7. Rollout, for T3

Plan this before merge, and get it confirmed:

- **Order of deployment.** For contract and schema changes, follow expand, migrate, contract across releases: the expanded form ships first, consumers move, the old form is removed last. Each release must work with the version before and after it.
- **Migrations** are backward compatible with the code currently running, are tested against realistic data volume, and state how long they take and what they lock.
- **Exposure.** Prefer a feature flag that is off by default, or a staged rollout, where the repo supports it.
- **Signals.** Name the metric, log line or check that shows the change working, and the one that shows it failing.

## 8. Rollback

Write it before it is needed:

- The exact steps: revert commit, flag off, previous version, down-migration.
- What cannot be rolled back: deleted or transformed data, sent messages, external side effects. These need a backup or an explicit acceptance from the user.
- Test the rollback where that is practical, for example by running the down-migration in a scratch environment.

## 9. After release

- Check the signals named in section 7.
- Remove temporary flags, branches and worktrees once the change is stable, and schedule the contract step if one is pending.
- File the follow-ups from the change report in the team's tracker.
- Hand anything worth keeping to consolidate-knowledge, such as changelog and runbook updates.

## Adds to the change report

```
Delivered: <branch, commits, pull request> - CI <status>
Version: <proposed tag> - <deciding commits>
Rollout: <order, flag or stage, signals> | Rollback: <steps; irreversible parts>
Pending: <contract step, flag removal, follow-ups filed>
```
