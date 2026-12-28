#!/usr/bin/env bash
# Copies committed state of this repository into the sandbox workspace volume.
# Run on the host:
#
#   .devcontainer/scripts/sandbox-clone.sh [--allow-dirty] [--force] [revision]
#
#   revision       commit, branch or tag to start from (default: HEAD)
#   --allow-dirty  proceed although the working tree has uncommitted changes
#                  (they are not copied)
#   --force        replace a sandbox workspace that already has content
#
# The clone gets a branch named "sandbox" at the revision. Its remote "origin"
# is the HTTPS form of this checkout's GitHub remote "origin", the only form
# the proxy passes, so that the agent can push with gh. Without a GitHub
# remote the clone has no remote.
set -euo pipefail

project="devenv-backend-service"
image="$project-dev"
volume="${project}_workspace"

allow_dirty=0
force=0
revision=HEAD
while [ $# -gt 0 ]; do
  case "$1" in
    --allow-dirty) allow_dirty=1 ;;
    --force) force=1 ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) revision=$1 ;;
  esac
  shift
done

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(git -C "$here" rev-parse --show-toplevel)

if [ -n "$(git -C "$root" status --porcelain)" ]; then
  if [ "$allow_dirty" -eq 0 ]; then
    echo "The working tree has uncommitted changes, and they would not be copied." >&2
    echo "Commit or stash them, or pass --allow-dirty." >&2
    exit 1
  fi
  echo "warning: uncommitted changes are not copied into the sandbox" >&2
fi

if ! commit=$(git -C "$root" rev-parse --verify --quiet "$revision^{commit}"); then
  echo "not a commit: $revision" >&2
  exit 1
fi

# The GitHub remote in the HTTPS form, the only form the proxy passes.
remote=""
url=$(git -C "$root" remote get-url origin 2>/dev/null || true)
case "$url" in
  git@github.com:*) remote="https://github.com/${url#git@github.com:}" ;;
  ssh://git@github.com/*) remote="https://github.com/${url#ssh://git@github.com/}" ;;
  https://github.com/*) remote=$url ;;
esac
if [ -z "$remote" ]; then
  echo "warning: origin is missing or not a github.com URL without credentials; the sandbox has no remote" >&2
fi

if ! docker image inspect "$image" >/dev/null 2>&1; then
  docker compose -f "$here/../compose.yaml" build dev
fi

# On Linux the Dev Container CLI and the editor change the uid of "dev" in
# the dev container to the uid of the host user. The workspace must belong to
# that uid, so the throwaway containers below run with it. Elsewhere, and for
# root, "dev" keeps uid 1000.
owner=1000:1000
if [ "$(uname -s)" = Linux ] && [ "$(id -u)" -ne 0 ]; then
  owner="$(id -u):$(id -g)"
fi

# The throwaway containers mount the volume at /sandbox, a path that does not
# exist in the image: Docker resets the ownership of an empty volume that is
# mounted over an existing image directory.
#
# Give the root of the workspace volume to that uid. This container runs as
# root with the single capability to change ownership, has no network and
# sees nothing but the volume.
docker run --rm \
  --network none \
  --cap-drop ALL \
  --cap-add CHOWN \
  --security-opt no-new-privileges:true \
  --user root \
  --volume "$volume:/sandbox" \
  --entrypoint chown \
  "$image" "$owner" /sandbox

# A throwaway container without network or capabilities. The checkout is
# mounted read-only; only the workspace volume is writable.
docker run --rm \
  --network none \
  --cap-drop ALL \
  --security-opt no-new-privileges:true \
  --user "$owner" \
  --volume "$root:/src:ro" \
  --volume "$volume:/sandbox" \
  --env "SANDBOX_COMMIT=$commit" \
  --env "SANDBOX_FORCE=$force" \
  --env "SANDBOX_REMOTE=$remote" \
  --env "SANDBOX_USER_NAME=$(git -C "$root" config user.name || true)" \
  --env "SANDBOX_USER_EMAIL=$(git -C "$root" config user.email || true)" \
  --entrypoint bash \
  "$image" -euo pipefail -c '
    if [ -n "$(ls -A /sandbox)" ]; then
      if [ "$SANDBOX_FORCE" != 1 ]; then
        echo "The sandbox workspace already has content. Export what you need, then pass --force to replace it." >&2
        exit 1
      fi
      find /sandbox -mindepth 1 -delete
    fi
    # Git honours safe.directory only from a configuration file, not from -c.
    # This home directory disappears with the container.
    export HOME=/tmp
    git config --global --add safe.directory /src
    git config --global --add safe.directory /src/.git
    git clone --quiet --no-hardlinks /src /sandbox
    cd /sandbox
    git checkout --quiet -B sandbox "$SANDBOX_COMMIT"
    git remote remove origin
    [ -z "$SANDBOX_REMOTE" ] || git remote add origin "$SANDBOX_REMOTE"
    [ -z "$SANDBOX_USER_NAME" ] || git config user.name "$SANDBOX_USER_NAME"
    [ -z "$SANDBOX_USER_EMAIL" ] || git config user.email "$SANDBOX_USER_EMAIL"
  '

echo "Sandbox workspace is at commit ${commit:0:12} on branch sandbox."
echo "Open it with:"
echo "  devcontainer up --workspace-folder . --config .devcontainer/sandbox/devcontainer.json"
echo "or choose the \"(sandbox)\" configuration in your editor."
echo "In sandbox mode, check 10 of the smoke test shows /workspace(volume)."
