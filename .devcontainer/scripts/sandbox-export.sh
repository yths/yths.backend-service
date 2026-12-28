#!/usr/bin/env bash
# Brings commits from the sandbox workspace into this repository for review.
# Run on the host:
#
#   .devcontainer/scripts/sandbox-export.sh [branch]
#
#   branch  branch in the sandbox to export (default: sandbox)
#
# The commits arrive as the local branch agent/<branch>. Nothing is merged and
# nothing is pushed.
set -euo pipefail

project="devenv-backend-service"
image="$project-dev"
volume="${project}_workspace"

branch=${1:-sandbox}
if ! git check-ref-format --branch "$branch" >/dev/null 2>&1; then
  echo "not a valid branch name: $branch" >&2
  exit 2
fi

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(git -C "$here" rev-parse --show-toplevel)

if ! docker volume inspect "$volume" >/dev/null 2>&1; then
  echo "There is no sandbox workspace. Create one with sandbox-clone.sh." >&2
  exit 1
fi

bundle=$(mktemp "${TMPDIR:-/tmp}/sandbox-export.XXXXXX")
trap 'rm -f "$bundle"' EXIT

# The same uid that sandbox-clone.sh gave the workspace to.
owner=1000:1000
if [ "$(uname -s)" = Linux ] && [ "$(id -u)" -ne 0 ]; then
  owner="$(id -u):$(id -g)"
fi

# A throwaway container without network or capabilities reads the workspace
# volume read-only and writes the bundle to standard output.
docker run --rm \
  --network none \
  --cap-drop ALL \
  --security-opt no-new-privileges:true \
  --user "$owner" \
  --env HOME=/tmp \
  --volume "$volume:/sandbox:ro" \
  --entrypoint git \
  "$image" -C /sandbox bundle create - "refs/heads/$branch" > "$bundle"

git -C "$root" bundle verify --quiet "$bundle"
git -C "$root" fetch --quiet "$bundle" "refs/heads/$branch:refs/heads/agent/$branch"

count=$(git -C "$root" rev-list --count "HEAD..agent/$branch")
echo "Fetched $count new commit(s) into agent/$branch. Nothing was merged or pushed."
echo "Review with:"
echo "  git log --oneline HEAD..agent/$branch"
echo "  git diff HEAD...agent/$branch"
