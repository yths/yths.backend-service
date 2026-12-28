#!/usr/bin/env bash
# Installs the project's locked dependencies, and creates the project first
# (and the Git repository) when the directory holds none yet. Runs inside the dev container, in the
# project directory: when the container is created, and in smoke check 8.
#
#   project-setup [--no-create]
#
#   --no-create  never create a project; report the missing files instead
#
# Files that exist are never changed.
set -euo pipefail

# One line per language: manifest, lockfile, and the command that writes the lockfile.
languages=(
  "pyproject.toml|uv.lock|uv lock"
)

create=1
case "${1:-}" in
  "") ;;
  --no-create) create=0 ;;
  *) echo "unknown option: $1" >&2; exit 2 ;;
esac

# Lists what makes this more than a new repository: everything except hidden
# files, a README, a licence, docs/, the agents' instructions and the justfile. A file that
# pins a toolchain version counts too, although it is hidden.
project_files() {
  local entry
  for entry in * .python-version .nvmrc .node-version; do
    if [ ! -e "$entry" ] && [ ! -L "$entry" ]; then
      continue
    fi
    case "$entry" in
      README* | LICENSE* | AGENTS.md | CLAUDE.md | docs | justfile) ;;
      *) printf '%s\n' "$entry" ;;
    esac
  done
}

# Builds the project in a temporary directory, so that a failed download
# leaves nothing half-made behind.
create_project() {
  local new
  new=$(mktemp -d)
  # shellcheck disable=SC2064 # the path is meant to be expanded now
  trap "rm -rf '$new'" EXIT
  echo "No project here yet: creating one."
  (
    cd "$new"
    uv init --quiet --bare --no-workspace --name "backend-service"
    uv add --quiet --no-sync --dev mypy "pytest>=9" ruff
  )
  # The settings of the quality-gates skill.
  cat >> "$new/pyproject.toml" <<'TOML'

[tool.ruff]
line-length = 120

[tool.ruff.lint]
# In addition to ruff's own default rules, which uv.lock pins with ruff.
extend-select = ["E", "W", "F", "I", "N", "UP", "B", "C4", "SIM", "PTH", "RUF", "S", "BLE", "PGH"]

[tool.ruff.lint.per-file-ignores]
# pytest tests are written with assert.
"**/tests/**" = ["S101"]

[tool.mypy]
strict = true
warn_unreachable = true

[tool.pytest]
strict = true

TOML
  mkdir "$new/tests"
  cat > "$new/tests/test_first.py" <<'PY'
# pytest fails when it finds no tests. Replace this one with the first real test.
def test_first() -> None:
    assert True
PY
  [ -e .gitignore ] || printf '%s\n' '.venv/' '__pycache__/' > "$new/.gitignore"
  # A .git that Git cannot read here, such as a worktree's, still counts.
  if [ ! -e .git ] && ! git rev-parse --git-dir >/dev/null 2>&1; then
    git init --quiet --initial-branch=main
    echo "Created: a Git repository with the branch main."
  fi
  cp -R "$new/." .
  echo "Created: $(cd "$new" && find . -type f | sed 's|^\./||' | sort | paste -sd ' ' -). Review and commit them."
}

# Explains a failure when the project asks for a Python that this container
# does not have. Returns 1 when that is not the reason.
explain_version() {
  local found
  if found=$(uv python find --system 2>&1) && ! grep -q 'incompatible' <<< "$found"; then
    return 1
  fi
  cat >&2 <<TEXT

The project asks for a Python version that this container does not have.
  Container: $(python --version 2>&1)
  Project:   $( (grep -Hs . .python-version; grep -Hs '^requires-python' pyproject.toml) | paste -sd ' ' -)
Change one of the two:
  - The project: set .python-version and requires-python to the container's
    version, then run "uv lock" in the container.
  - The container: on the host, run
    copier update --data python_version=<full version>
    devcontainer up --workspace-folder . --remove-existing-container
TEXT
}

# project_files lists the manifests and lockfiles too.
if [ "$create" -eq 1 ] && [ -z "$(project_files)" ]; then
  create_project
fi

# Everything is checked before anything is installed.
for language in "${languages[@]}"; do
  IFS='|' read -r manifest lockfile lock_command <<< "$language"
  if [ ! -e "$manifest" ]; then
    echo "There is no $manifest in $PWD, so there is nothing to install." >&2
    if [ -n "$(project_files)" ]; then
      echo "The repository is not empty, so no project is created. Found: $(project_files | head -n 5 | paste -sd ' ' -)" >&2
    fi
    echo "Create $manifest and $lockfile in the container, then run \"project-setup\" there." >&2
    exit 1
  fi
  if [ ! -e "$lockfile" ]; then
    if [ "$lockfile" = uv.lock ]; then
      explain_version && exit 1
    fi
    echo "$manifest has no $lockfile next to it. Run \"$lock_command\" in the container and commit $lockfile:" >&2
    echo "  devcontainer exec --workspace-folder . $lock_command" >&2
    exit 1
  fi
done

status=0
uv sync --locked || status=$?
if [ "$status" -ne 0 ]; then
  explain_version || true
  exit "$status"
fi
