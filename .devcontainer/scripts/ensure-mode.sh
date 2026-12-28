#!/usr/bin/env bash
# Mode guard. Runs on the host before the dev container is created or started,
# as the initializeCommand of both devcontainer.json files:
#
#   .devcontainer/scripts/ensure-mode.sh attended|sandbox
#
# Attended and sandbox mode use the same Compose service. The Dev Container
# CLI and editors keep a dev container that already exists, whichever mode
# created it. Without this guard, a sandbox started after attended work would
# still have the host checkout as its workspace.
#
# The guard removes a dev container whose workspace does not belong to the
# requested mode, so that the step after it creates the right one. It decides
# by the mount at /workspace: a bind mount is attended mode, a volume is
# sandbox mode. A container of the requested mode is left alone.
set -euo pipefail

mode=${1:-}
case "$mode" in
  attended) want=bind ;;
  sandbox) want=volume ;;
  *)
    echo "usage: $0 attended|sandbox" >&2
    exit 2
    ;;
esac

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
compose_file="$here/../compose.yaml"

# Every dev container of this project, running or stopped.
containers=$(docker compose -f "$compose_file" ps --all --quiet dev)
for container in $containers; do
  have=$(docker inspect "$container" \
    --format '{{range .Mounts}}{{if eq .Destination "/workspace"}}{{.Type}}{{end}}{{end}}')
  if [ "$have" != "$want" ]; then
    echo "ensure-mode: removing the dev container of the other mode (its workspace is a ${have:-missing} mount; $mode mode needs a $want mount)."
    docker rm --force "$container" >/dev/null
  fi
done
