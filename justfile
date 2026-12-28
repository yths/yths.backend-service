# The project's commands. This file belongs to the project: the template writes
# it once and never overwrites it. The recipe names are fixed, see
# .agents/skills/quality-gates/SKILL.md; add others freely.

set positional-arguments

# List the recipes
default:
    @just --list

# Install the environment from the lockfile
sync:
    uv sync --locked

# Lint, writing nothing
lint:
    uv run --locked ruff check .

# Check the formatting, writing nothing
fmt-check:
    uv run --locked ruff format --check .

# Static type check
typecheck:
    uv run --locked mypy .

# Run the tests
test:
    uv run --locked pytest -q

# Every gate
check: lint fmt-check typecheck test

# Apply safe lint fixes and format
fix:
    uv run --locked ruff check --fix .
    uv run --locked ruff format .

# Succeed only if TEST runs and fails: pytest exits with 1. A misspelled name or a broken file exits with another code
red TEST:
    @uv run --locked pytest -q "$1"; status=$?; [ "$status" -eq 1 ] || { echo "not red: pytest exited with $status, expected 1 (a failing test). 2 or 4: the file does not load or has no such test; if the code to import does not exist yet, add a stub first" >&2; exit 1; }

# Succeed only if TEST passes
green TEST:
    uv run --locked pytest -q "$1"

# Remove caches
clean:
    rm -rf .mypy_cache .pytest_cache .ruff_cache
