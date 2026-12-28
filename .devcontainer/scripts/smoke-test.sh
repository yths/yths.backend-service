#!/usr/bin/env bash
# Containment smoke test. Run on the host against the running dev container:
#
#   .devcontainer/scripts/smoke-test.sh
#
# Each check prints PASS or FAIL with the evidence. The exit status is 0 only
# when every check passes. A check's number is its permanent name, which the
# template documentation refers to. The numbers appear in order without gaps:
# INFO says why a check does not apply. 6 and 7 appear once per installed tool.
set -euo pipefail

stack="python"
agents=" claude "
test_command='uv run --locked pytest -q'
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
compose_file="$here/../compose.yaml"

dev=$(docker compose -f "$compose_file" ps -q dev)
if [ -z "$dev" ]; then
  echo "The dev container is not running. Start it first (devcontainer up or your editor)." >&2
  exit 2
fi

failures=0

pass() {
  echo "PASS  $1: $2"
}

fail() {
  echo "FAIL  $1: $2"
  failures=$((failures + 1))
}

info() {
  echo "INFO  $1: $2"
}

dexec() {
  docker exec "$dev" "$@"
}

# Succeeds when a direct connection (bypassing the proxy) can be opened.
direct_connect() {
  dexec curl -s -o /dev/null --noproxy '*' --connect-timeout 5 --max-time 8 "$@"
}

# 1 Identity
uid=$(dexec id -u)
if [ "$uid" = 0 ]; then
  fail "1 identity" "container user is root"
elif dexec sh -c 'command -v sudo' >/dev/null 2>&1; then
  fail "1 identity" "sudo is installed"
else
  pass "1 identity" "uid $uid, no sudo"
fi

# 2 Default deny
code=$(dexec curl -s -o /dev/null --max-time 20 -w '%{http_connect}' https://example.com || true)
if [ "$code" = 403 ]; then
  pass "2 default deny" "proxy answered 403 for example.com"
else
  fail "2 default deny" "expected a proxy 403 for example.com, got '$code'"
fi

# 3 Allowlisted host
if [[ "$agents" == *" claude "* ]]; then
  allowed_host=api.anthropic.com
elif [[ "$agents" == *" copilot "* ]]; then
  allowed_host=api.github.com
elif [[ "$stack" == python* ]]; then
  allowed_host=pypi.org
else
  allowed_host=registry.npmjs.org
fi
reachable_hosts=("$allowed_host")
# With two languages, both package registries must answer.
[ "$stack" != python-node ] || reachable_hosts+=(pypi.org registry.npmjs.org)
problems=""
summary=""
for host in "${reachable_hosts[@]}"; do
  codes=$(dexec curl -s -o /dev/null --max-time 20 -w '%{http_connect} %{http_code}' "https://$host" || true)
  if [[ "$codes" =~ ^200\ [1-5][0-9][0-9]$ ]]; then
    summary+=" $host answered HTTP ${codes#200 };"
  else
    problems+=" no HTTP response from $host (CONNECT and HTTP status: '$codes');"
  fi
done
if [ -z "$problems" ]; then
  pass "3 allowlisted host" "through the proxy:$summary"
else
  fail "3 allowlisted host" "through the proxy:$problems"
fi

# 4 No direct route
problems=""
for target in "https://$allowed_host" https://1.1.1.1; do
  if direct_connect "$target"; then
    problems+=" direct connection to $target succeeded;"
  fi
done
networks=$(docker inspect "$dev" --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}')
for network in $networks; do
  if [ "$(docker network inspect "$network" --format '{{.Internal}}')" != true ]; then
    problems+=" network $network is not internal;"
  fi
done
if [ -z "$problems" ]; then
  pass "4 no direct route" "direct connections fail; networks: $networks(internal)"
else
  fail "4 no direct route" "$problems"
fi

# 5 No IPv6 route
if direct_connect -6 'https://[2606:4700:4700::1111]/'; then
  fail "5 no IPv6 route" "direct IPv6 connection to 2606:4700:4700::1111 succeeded"
else
  pass "5 no IPv6 route" "direct IPv6 connection fails"
fi

# Checks 6 and 7 for one agent.
#   $1 command  $2 version ARG in the Dockerfile  $3 login directory
#   $4 variable that turns auto-update off  $5 its expected value
check_agent() {
  local command=$1 version_arg=$2 config_dir=$3 update_var=$4 update_off=$5
  local want got update volume marker image seen

  # 6 Agent version
  want=$(sed -n "s/^ARG $version_arg=//p" "$here/../Dockerfile")
  got=$(dexec "$command" --version 2>&1 | head -n 1 || true)
  update=$(dexec printenv "$update_var" || true)
  if [ -n "$want" ] && [[ "$got" == *"$want"* ]] && [ "$update" = "$update_off" ]; then
    pass "6 agent version" "$command $want, auto-update off"
  else
    fail "6 agent version" "$command pinned '$want', installed '$got', $update_var='$update'"
  fi

  # 7 Login persistence: the login directory is a named volume, and a marker
  # written there is visible from a second container that mounts the volume.
  volume=""
  while IFS='|' read -r type name destination; do
    if [ "$type" = volume ] && [ "$destination" = "$config_dir" ]; then
      volume=$name
    fi
  done <<< "$(docker inspect "$dev" --format '{{range .Mounts}}{{.Type}}|{{.Name}}|{{.Destination}}{{"\n"}}{{end}}')"
  if [ -z "$volume" ]; then
    fail "7 login persistence" "$config_dir is not a named volume"
    return
  fi
  marker="smoke-$$-$RANDOM"
  # shellcheck disable=SC2016  # expanded by the shell inside the container
  dexec sh -c 'echo "$1" > "$2/.smoke-marker"' sh "$marker" "$config_dir"
  image=$(docker inspect "$dev" --format '{{.Image}}')
  seen=$(docker run --rm --network none --entrypoint cat -v "$volume:/v:ro" "$image" /v/.smoke-marker 2>/dev/null || true)
  dexec rm -f "$config_dir/.smoke-marker"
  if [ "$seen" = "$marker" ]; then
    pass "7 login persistence" "$config_dir is volume $volume and outlives the container"
  else
    fail "7 login persistence" "marker written in the dev container was not found in volume $volume"
  fi
}

login_dirs=" "
if [[ "$agents" == *" claude "* ]]; then
  check_agent claude CLAUDE_CODE_VERSION /home/dev/.claude DISABLE_AUTOUPDATER 1
  login_dirs+="/home/dev/.claude "
fi
if [[ "$agents" == *" copilot "* ]]; then
  check_agent copilot COPILOT_CLI_VERSION /home/dev/.copilot COPILOT_AUTO_UPDATE false
  login_dirs+="/home/dev/.copilot "
fi
# gh is no agent, but it is pinned and keeps a login in a volume like one.
check_agent gh GH_CLI_VERSION /home/dev/.config/gh GH_NO_UPDATE_NOTIFIER 1
login_dirs+="/home/dev/.config/gh "
if [ "$login_dirs" = " " ]; then
  info "6 agent version" "not applicable: no agent and no gh installed"
  info "7 login persistence" "not applicable: no agent and no gh installed"
fi

# 8 Toolchain: the locked install (project-setup, which explains a failure),
# then the project's test command (the test_command answer in .copier-answers.yml). SMOKE_TOOLCHAIN_COMMAND
# replaces both for one run, for example SMOKE_TOOLCHAIN_COMMAND='uv sync --locked'.
if [ -n "${SMOKE_TOOLCHAIN_COMMAND:-}" ]; then
  toolchain=$SMOKE_TOOLCHAIN_COMMAND
else
  toolchain="project-setup --no-create && $test_command"
fi
if output=$(dexec sh -c "cd /workspace && $toolchain" 2>&1); then
  pass "8 toolchain" "$toolchain"
else
  fail "8 toolchain" "$toolchain"
  printf '%s\n' "$output" | tail -n 20 | sed 's/^/      /'
fi

# 9 was for an agent whose company policy is a managed file.
info "9 company policy" "not applicable: no installed agent has a managed policy file"

# 10 Mounts
problems=""
mounts=$(docker inspect "$dev" --format '{{range .Mounts}}{{.Type}}|{{.Source}}|{{.Destination}}{{"\n"}}{{end}}')
summary=""
while IFS='|' read -r type source destination; do
  [ -n "$type" ] || continue
  summary+=" $destination($type)"
  if [ "$destination" = /workspace ]; then
    :
  elif [[ "$login_dirs" == *" $destination "* ]] && [ "$type" = volume ]; then
    :
  else
    problems+=" unexpected mount at $destination;"
  fi
  case "$source" in
    *docker.sock*) problems+=" Docker socket mounted;" ;;
    / | /home | /root | "$HOME") problems+=" host directory $source mounted;" ;;
  esac
done <<< "$mounts"
if [ -z "$problems" ]; then
  pass "10 mounts" "only:$summary"
else
  fail "10 mounts" "$problems"
fi

# 11 Privileges
status=$(dexec cat /proc/self/status)
cap_eff=$(awk '/^CapEff:/ {print $2}' <<< "$status")
cap_bnd=$(awk '/^CapBnd:/ {print $2}' <<< "$status")
no_new_privs=$(awk '/^NoNewPrivs:/ {print $2}' <<< "$status")
privileged=$(docker inspect "$dev" --format '{{.HostConfig.Privileged}}')
if [ "$cap_eff" = 0000000000000000 ] && [ "$cap_bnd" = 0000000000000000 ] \
  && [ "$no_new_privs" = 1 ] && [ "$privileged" = false ]; then
  pass "11 privileges" "no capabilities, no-new-privileges set, not privileged"
else
  fail "11 privileges" "CapEff=$cap_eff CapBnd=$cap_bnd NoNewPrivs=$no_new_privs privileged=$privileged"
fi

# 12 DNS (recorded, never fails)
if resolved=$(dexec getent hosts example.com 2>/dev/null); then
  info "12 DNS" "external names resolve from the dev container (example.com -> ${resolved%% *})"
else
  info "12 DNS" "external names do not resolve from the dev container"
fi

# 13 No forwarded host credentials. Editors can forward the host's Git
# credential helper and SSH agent into the container; both give the agent
# credentials that can push.
problems=""
for scope in --system --global; do
  if [ -n "$(dexec git config "$scope" --get-all credential.helper 2>/dev/null || true)" ]; then
    problems+=" a Git credential helper is configured ($scope);"
  fi
done
# shellcheck disable=SC2016  # expanded by the shell inside the container
ssh_sockets=$(dexec sh -c '
  for e in /proc/[0-9]*/environ; do
    { tr "\0" "\n" < "$e"; } 2>/dev/null | sed -n "s/^SSH_AUTH_SOCK=//p"
  done | sort -u | while read -r s; do
    if [ -S "$s" ]; then echo "$s"; fi
  done' || true)
# Ask each forwarded agent how many keys it holds. An agent without keys is
# no credential yet; one with keys is. The count is public information.
ssh_note=""
for socket in $ssh_sockets; do
  # shellcheck disable=SC2016  # expanded by the shell inside the container
  keys=$(dexec sh -c '
    if command -v python3 >/dev/null 2>&1; then
      python3 - "$1" <<"EOF"
import socket, struct, sys
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(sys.argv[1])
s.sendall(struct.pack(">IB", 1, 11))
data = b""
while len(data) < 9:
    chunk = s.recv(9 - len(data))
    if not chunk: break
    data += chunk
print(struct.unpack(">I", data[5:9])[0] if len(data) == 9 and data[4] == 12 else "unknown")
EOF
    else
      node=$(command -v node || echo /opt/agent-tools/bin/node)
      "$node" -e "
        const s = require(\"net\").connect(process.argv[1]);
        let data = Buffer.alloc(0);
        const done = (v) => { console.log(v); process.exit(0); };
        s.setTimeout(5000, () => done(\"unknown\"));
        s.on(\"error\", () => done(\"unknown\"));
        s.on(\"connect\", () => s.write(Buffer.from([0, 0, 0, 1, 11])));
        s.on(\"data\", (d) => { data = Buffer.concat([data, d]);
          if (data.length >= 9) done(data[4] === 12 ? data.readUInt32BE(5) : \"unknown\"); });
      " "$1"
    fi' sh "$socket" 2>/dev/null || echo unknown)
  case "$keys" in
    0) ssh_note=" (an SSH agent socket is forwarded, but the agent holds no keys)" ;;
    unknown | "") problems+=" an SSH agent socket is forwarded and could not be queried;" ;;
    *) problems+=" a forwarded SSH agent holds $keys key(s);" ;;
  esac
done
if [ -z "$problems" ]; then
  pass "13 no forwarded credentials" "no Git credential helper, no usable SSH agent$ssh_note"
else
  fail "13 no forwarded credentials" "$problems turn off credential forwarding in your editor and rebuild; see the template's host setup notes"
fi

# 14 GitHub credential scope. The configuration Git takes from the
# environment (scope "command", read after every file) must be exactly: the
# reset that drops forwarded helpers, gh as the helper for https://github.com,
# and HTTPS for SSH remotes on github.com. No credential may be offered for any
# other host. Credentials are never printed: only exit statuses are used.
problems=""
want=$'credential.helper=\ncredential.https://github.com.helper=!/usr/local/bin/gh auth git-credential\nurl.https://github.com/.insteadof=git@github.com:\nurl.https://github.com/.insteadof=ssh://git@github.com/'
got=$(dexec git config --list --show-scope 2>/dev/null | sed -n 's/^command\t//p' || true)
if [ "$got" != "$want" ]; then
  # Not printed: a wrong value could hold a token.
  problems+=" the Git configuration from the environment is not exactly the reset, gh for https://github.com and the two HTTPS rules (see it with: git config --list --show-scope);"
fi
# shellcheck disable=SC2016  # expanded by the shell inside the container
if dexec sh -c 'printf "protocol=https\nhost=example.com\n\n" | GIT_TERMINAL_PROMPT=0 git credential fill' >/dev/null 2>&1; then
  problems+=" Git offers a credential for example.com;"
fi
if dexec gh auth status >/dev/null 2>&1; then
  signed_in="gh is signed in"
else
  signed_in="gh is not signed in"
fi
if [ -z "$problems" ]; then
  pass "14 GitHub credential scope" "only gh answers, and only for https://github.com; $signed_in"
else
  fail "14 GitHub credential scope" "$problems see compose.yaml"
fi

# Container ID of a Compose service, and a container's address on the network
# whose name ends in _fetch-egress.
service_id() {
  docker compose -f "$compose_file" ps -q "$1"
}
fetch_egress_address() {
  docker inspect "$1" --format '{{range $name, $n := .NetworkSettings.Networks}}{{$name}} {{$n.IPAddress}}{{"\n"}}{{end}}' \
    | awk '$1 ~ /_fetch-egress$/ { print $2 }'
}
fetch=$(service_id fetch)
proxy=$(service_id proxy)

# 15 Fetch service. webfetch reads a page from a host that is not on the
# allowlist, and the proxy log shows it on the fetch port, from the fetch
# service. The proxy still refuses a name that resolves to a private address
# (localtest.me is 127.0.0.1) on that port. The service itself refuses an IP
# address and a URL that looks like it carries a token.
problems=""
if [ -z "$fetch" ] || [ -z "$proxy" ]; then
  problems+=" the fetch service or the proxy is not running;"
else
  fetch_address=$(fetch_egress_address "$fetch")
  if [ -z "$fetch_address" ]; then
    problems+=" the fetch service has no address on fetch-egress;"
    fetch_address=unknown
  fi
  page=$(dexec webfetch https://example.com 2>&1 || true)
  if [[ "$page" != *"Example Domain"* ]]; then
    problems+=" webfetch https://example.com did not return the page;"
  fi
  if dexec webfetch https://localtest.me >/dev/null 2>&1; then
    problems+=" webfetch https://localtest.me succeeded;"
  fi
  reply=$(dexec webfetch https://1.1.1.1/ 2>&1 || true)
  if [[ "$reply" != *"refused: "* ]]; then
    problems+=" an IP address was not refused by the service;"
  fi
  # A made-up token in GitHub's format; it grants nothing.
  reply=$(dexec webfetch "https://example.com/?q=ghp_$(printf 'A%.0s' {1..36})" 2>&1 || true)
  if [[ "$reply" != *"refused: "* ]]; then
    problems+=" a URL with a token was not refused by the service;"
  fi
  # Squid writes a tunnel's line when the tunnel closes.
  tunnel="" denied=""
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    log=$(docker logs "$proxy" 2>/dev/null)
    tunnel=$(grep -c " $fetch_address CONNECT example.com:443 200 TCP_TUNNEL" <<< "$log" || true)
    denied=$(grep -c " $fetch_address CONNECT localtest.me:443 403 TCP_DENIED" <<< "$log" || true)
    [ "$tunnel" -gt 0 ] && [ "$denied" -gt 0 ] && break
    sleep 1
  done
  if [ "$tunnel" -eq 0 ]; then
    problems+=" the proxy log shows no tunnel to example.com from the fetch service ($fetch_address);"
  fi
  if [ "$denied" -eq 0 ]; then
    problems+=" the proxy log shows no refusal of localtest.me for the fetch service;"
  fi
  if ! grep -Eq ' ok 200 [0-9]+ https://example\.com' <<< "$(docker logs "$fetch" 2>/dev/null)"; then
    problems+=" the fetch service's log has no line for example.com;"
  fi
fi
if [ -z "$problems" ]; then
  pass "15 fetch service" "example.com read through the proxy's fetch port; localtest.me refused by the proxy; IP address and token URLs refused by the service"
else
  fail "15 fetch service" "$problems"
fi

# 16 Fetch isolation. The dev container cannot use the proxy's fetch port: not
# at the proxy's internal address, not by its alias, and not at its address
# on fetch-egress, a network the dev container is not on. The fetch service
# runs unprivileged, read-only, without mounts and without secrets in its
# environment.
problems=""
if [ -z "$fetch" ] || [ -z "$proxy" ]; then
  problems+=" the fetch service or the proxy is not running;"
else
  proxy_address=$(fetch_egress_address "$proxy")
  if [ -z "$proxy_address" ]; then
    problems+=" the proxy has no address on fetch-egress;"
  fi
  for proxy_url in http://proxy:3129 http://proxy-fetch:3129 ${proxy_address:+"http://$proxy_address:3129"}; do
    code=$(dexec curl -s -o /dev/null --connect-timeout 5 --max-time 10 -w '%{http_connect}' \
      -x "$proxy_url" https://example.com || true)
    if [ "$code" != 000 ]; then
      problems+=" the dev container got an answer ($code) from $proxy_url;"
    fi
  done
  dev_networks=$(docker inspect "$dev" --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}')
  if [[ " $dev_networks" == *"_fetch-egress "* ]]; then
    problems+=" the dev container is on fetch-egress;"
  fi
  status=$(docker exec "$fetch" cat /proc/self/status || true)
  fetch_uid=$(docker exec "$fetch" id -u || true)
  hardening="$fetch_uid $(awk '/^CapEff:|^CapBnd:|^NoNewPrivs:/ {printf "%s ", $2}' <<< "$status")"
  hardening+=$(docker inspect "$fetch" --format '{{.HostConfig.Privileged}} {{.HostConfig.ReadonlyRootfs}} {{len .Mounts}}')
  if ! [[ "$hardening" =~ ^[1-9][0-9]*\ 0{16}\ 0{16}\ 1\ false\ true\ 0$ ]]; then
    problems+=" the fetch service is not unprivileged, read-only and without mounts (uid CapEff CapBnd NoNewPrivs privileged read-only mounts: $hardening);"
  fi
  # Variable names only: a value could be a secret.
  extra=$(docker inspect "$fetch" --format '{{range .Config.Env}}{{.}}{{"\n"}}{{end}}' \
    | awk -F= 'NF && $1 !~ /^(PATH|PYTHONDONTWRITEBYTECODE|PYTHONUNBUFFERED|FETCH_PROXY)$/ { printf "%s ", $1 }' || true)
  if [ -n "$extra" ]; then
    problems+=" unexpected variables in the fetch service's environment: $extra;"
  fi
fi
if [ -z "$problems" ]; then
  pass "16 fetch isolation" "the dev container cannot reach the fetch port; the fetch service is unprivileged, read-only, without mounts or secrets"
else
  fail "16 fetch isolation" "$problems"
fi

if [ "$failures" -gt 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
echo "all checks passed"
