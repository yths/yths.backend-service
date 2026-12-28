---
name: quality-gates
description: "Use when setting up or changing a repository's checks: the justfile and its recipe names, linter, formatter, type checker or test settings, a check that has become slow, or a repository that does not have the standard checks yet."
---

# Quality Gates

Conditional skill. Output: a `justfile` whose `check` recipe is the gate that verify-and-repair runs. This skill owns the names of the recipes, the Python settings and the speed of the gate. They are the same in every repository.

## 1. Recipe names

`just` is the task runner. These names are fixed:

| Recipe | Does |
|---|---|
| `sync` | Install the environment from the lockfile |
| `lint` | Lint, writing nothing |
| `fmt-check` | Check the formatting, writing nothing |
| `typecheck` | Static type check |
| `test` | Run the tests |
| `check` | `lint`, `fmt-check`, `typecheck` and `test` |
| `fix` | Apply safe lint fixes and format. The only one that writes |
| `red TEST` | Succeed only if TEST runs and fails |
| `green TEST` | Succeed only if TEST passes |
| `clean` | Remove caches |

Reserved, for a repository that has the task: `run`, `cov` (tests with coverage), `test-serial` (without parallelism), `test-all` and `check-all` (with the slow tests, see section 3).

- Add other recipes freely, but do not give a task from these lists another name, and no alias.
- Leave out a recipe whose task the repository does not have, and take it out of `check`.
- Each gate checks one thing, and `check` names every gate, so that a failure is reported under its own name.

## 2. Python settings

`assets/python-checks.toml` holds the settings for `pyproject.toml`: ruff's default rules plus stricter sets, mypy in strict mode, and pytest in strict mode, which needs pytest 9. The versions are pinned by `uv.lock`; raising one can bring new findings and is a change of its own.

- A repository may add rules and its own paths. It may not remove or loosen a setting.
- An exception is agreed with the user first; core rule 2 forbids suppressing a finding on your own. It is as narrow as possible, one rule on one line or for one file, and has a comment that says why and when it can go. A framework that conflicts with a rule is a reason; the number of findings is not.
- Tests are type-checked too.

## 3. Speed

`check` stays under a minute, because a slower gate is not run between commits. When it is slower, profile first (`pytest --durations=30`), then take the first remedy that works:

1. **Run the tests in parallel,** with `pytest-xdist` in the `test` recipe. Tests that fail only in parallel share state; fix them.
2. **Split off a slow tier,** only if a few tests take most of the time. Mark them `slow`, leave them out of `test`, and add `test-all` and `check-all`. A branch must pass `check-all` before it is merged. Every test runs in at least one of the two gates.

## 4. A repository without these checks

Introduce them as a change of their own, never inside another task. Until then, use the gates the repository has and report the gap.

1. Record what the current gates report.
2. Add the missing recipes; keep the commands behind them. Rename a recipe that has another name, with its uses in CI and the docs. In a Node.js project whose tests do not run with `node --test`, put its runner in `red` and `green`.
3. Python: add the tools with `uv add --dev ruff mypy "pytest>=9"` and merge the settings. pytest reads `[tool.pytest]` or `[tool.pytest.ini_options]`, not both: move existing options.
4. Commit the result of `just fix` on its own, then fix the remaining findings by hand in reviewable steps.
5. If the findings are too many for one change, stop and agree on the order with the user. An agreed exception per file is listed in the settings, with the comment from section 2, and removed as the files are cleaned up.
6. Make CI run `just check`.

## Adds to the change report

```
Gates: <recipes added or changed> - `just check` <seconds>
Exceptions: <rule, file, reason> or none
```
