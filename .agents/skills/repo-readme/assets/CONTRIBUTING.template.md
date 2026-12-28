<!--
  CONTRIBUTING TEMPLATE (for people who change the project; users read the README)
  Delete every HTML comment before publishing. Delete every section you cannot fill with real content.
  Target: 40-80 rendered lines.

  Rules:
  - Every command must exist and work as written. Take them from CI and the task runner.
  - Link to what is documented elsewhere (architecture, decisions, agent instructions); do not copy it.
  - Plain Markdown only: no badges, no HTML, no emoji as bullets.
-->

# Contributing to Project Name

<!-- 1. SCOPE: one or two sentences. Which contributions are welcome, and what to discuss first. -->
Bug fixes and documentation are welcome as pull requests. Open an [issue](../../issues) before you start on a larger change.

<!-- 2. SETUP: from a fresh clone to a passing test run. State the prerequisites. -->
## Set up

Requires: the runtime and tools a contributor needs.

```sh
just sync
just test
```

<!-- 3. CHECKS: exactly what CI runs, one line each. -->
## Checks

Run these before you open a pull request. CI runs the same ones.

```sh
just check
```

`just fix` applies safe lint fixes and formats the code. `just --list` shows every command.

<!-- 4. WORKFLOW: keep these conventions; they are the same in every repository. Adjust the examples. -->
## Make a change

1. Create a short-lived branch from the default branch, named like `feat/export-csv`.
2. Keep to one concern. Write the test first, see it fail, then write the code.
3. Update the documentation that the change makes wrong.
4. Commit with [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/), for example `feat(export): add parquet output`. Mark a breaking change with `!` and a `BREAKING CHANGE:` footer.
5. Open a pull request. Say what changed and why, how you tested it, and what could go wrong. A maintainer merges it with a merge commit.

<!-- 5. RELEASES: who releases, and where the notes are. -->
## Releases

Releases are tags on the default branch and follow [Semantic Versioning](https://semver.org/). A maintainer creates them; see [what changed](CHANGELOG.md).

<!-- 6. EXPERIMENTS AND CREATIVE WORK (optional): only for research, data or generative projects. -->
## Experiments and creative work

- State the question or intent, the parameters and the random seed.
- Add a sample of the output, and say what a good result looks like.

<!-- 7. LINKS (optional): one line per destination. -->
## More

- [Architecture and decisions](docs/decisions.md)
- [Instructions for coding agents](AGENTS.md)
