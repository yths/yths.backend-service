#!/usr/bin/env bash
# Install the backend service on Arch Linux, in one command.
#
#     ./install.sh                  packages, valkey, credentials, the service, the pacman hook
#     ./install.sh --dev            also the development packages, and arm the pre-commit gate
#     ./install.sh --skip-hook      leave out the pacman hook (and pacman-contrib)
#     ./install.sh --dry-run        print what would happen and stop
#     ./install.sh --uninstall      stop and remove the service and the hook; keep the rest
#
# Run it from the clone, as your own user: the service is a systemd user unit that runs
# from this directory, and sudo is used only for packages, valkey and the hook. It asks for
# any credential in credentials.template.json that ~/.config/credentials.json lacks; press
# Enter to skip one.
#
# Everything it installs is listed in setup.toml. Safe to re-run, and re-running is how an
# update is applied: it restarts the service and refreshes the hook's copies.

set -euo pipefail

dry_run=false
development=false
hook=true
uninstall=false
for argument in "$@"; do
    case "$argument" in
        --dry-run) dry_run=true ;;
        --dev) development=true ;;
        --skip-hook) hook=false ;;
        --uninstall) uninstall=true ;;
        -h|--help) sed -n '2,16p' "$0" | sed 's/^# \?//'; exit 0 ;;
        *) printf 'unknown option: %s\n' "$argument" >&2; exit 2 ;;
    esac
done

say() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
warn() { printf '    %s\n' "$@" >&2; }
run() { if $dry_run; then printf '    would run: %s\n' "$*"; else "$@"; fi; }

repository_path="$(dirname "$(readlink -f "$0")")"
unit_directory="$HOME/.local/share/systemd/user"
unit_path="$unit_directory/backend.service"
hook_bin=/usr/local/bin
hook_files=(pacman-redis-updates update_count.py subprocess_safe.py)
hook_path=/etc/pacman.d/hooks/redis-updates.hook
credentials_path="$HOME/.config/credentials.json"

# --- refuse the machines this cannot work on, before changing anything -------------------
if [ "$(id -u)" -eq 0 ]; then
    printf 'Run this as your own user, not root: the service is a user unit, and sudo is\n' >&2
    printf 'called only where a package or a system path needs it.\n' >&2
    exit 1
fi
if ! command -v pacman >/dev/null 2>&1; then
    printf 'This installer is for Arch Linux and needs pacman. On another distribution,\n' >&2
    printf 'follow the manual steps in docs/install.md.\n' >&2
    exit 1
fi
case "$repository_path" in
    *[[:space:]%]*)
        printf 'The clone path %s holds whitespace or %%, which a systemd unit cannot carry\n' "$repository_path" >&2
        printf 'unescaped. Move the clone, e.g. to ~/repositories/yths.backend-service.\n' >&2
        exit 1 ;;
esac

if $uninstall; then
    say "Stopping and removing the service"
    run systemctl --user disable --now backend.service || true
    run rm -f "$unit_path"
    run systemctl --user daemon-reload
    say "Removing the pacman hook"
    run sudo rm -f "$hook_path" "${hook_files[@]/#/$hook_bin/}"
    say "Done"
    printf '    Kept: the packages, valkey and its data, %s, and this clone.\n' "$credentials_path"
    exit 0
fi

# --- the AUR helper: python-schedule and python-obsws are only in the AUR ----------------
if ! command -v yay >/dev/null 2>&1; then
    say "Installing yay"
    run sudo pacman -S --needed --noconfirm git base-devel
    build_directory="$(mktemp -d)"
    run git clone https://aur.archlinux.org/yay.git "$build_directory/yay"
    if ! $dry_run; then (cd "$build_directory/yay" && makepkg -si --noconfirm); fi
    run rm -rf "$build_directory"
fi

# --- packages, read from setup.toml so this script holds no list of its own --------------
groups="runtime"
$hook && groups="$groups hook"
$development && groups="$groups development"
packages="$(/usr/bin/python3 - "$repository_path/setup.toml" $groups <<'PYEOF'
import sys, tomllib
with open(sys.argv[1], "rb") as handle:
    groups = tomllib.load(handle)["packages"]
print(" ".join(dict.fromkeys(name for group in sys.argv[2:] for name in groups[group])))
PYEOF
)"
say "Installing packages: $groups"
# shellcheck disable=SC2086 -- the list is deliberately word-split into arguments.
run yay -S --needed --noconfirm $packages

# --- does the interpreter the unit runs see what was just installed? ---------------------
say "Checking that /usr/bin/python3 can import the service"
if ! run /usr/bin/python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import monitor' "$repository_path"; then
    warn "The packages are installed, but /usr/bin/python3 cannot import them; see the error above."
    exit 1
fi

say "Enabling valkey"
run sudo systemctl enable --now valkey.service

# --- credentials: ask only for what is missing, and never drop what is already there -----
if [ -t 0 ] && ! $dry_run; then
    say "Checking credentials in ~/.config/credentials.json"
    /usr/bin/python3 - "$repository_path/credentials.template.json" "$credentials_path" <<'PYEOF'
import getpass, json, os, sys

template_path, path = sys.argv[1], sys.argv[2]
with open(template_path, encoding="utf-8") as handle:
    wanted = list(json.load(handle))
try:
    with open(path, encoding="utf-8") as handle:
        credentials = json.load(handle)
except FileNotFoundError:
    credentials = {}
missing = [key for key in wanted if key not in credentials]
if not missing:
    print("    all present")
    sys.exit(0)
for key in missing:
    # getpass rather than input: a token typed at an echoing prompt stays in the scrollback.
    credentials[key] = getpass.getpass(f"    {key} (Enter to leave empty): ")
os.makedirs(os.path.dirname(path), exist_ok=True)
# Created 0600 rather than chmod'ed after, so the token is never on disk world-readable.
descriptor = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
    json.dump(credentials, handle, indent=4)
os.replace(path + ".tmp", path)
print(f"    wrote {', '.join(missing)} to {path}")
PYEOF
else
    say "Skipping credentials (not interactive); see docs/install.md to add them"
fi

# --- the service: a user unit, pointed at this clone wherever it is ----------------------
say "Installing and (re)starting backend.service"
run mkdir -p "$unit_directory"
if $dry_run; then
    printf '    would write: %s, running %s/monitor.py\n' "$unit_path" "$repository_path"
else
    sed "s#%h/repositories/yths.backend-service#$repository_path#g" \
        "$repository_path/backend.service" > "$unit_path"
fi
run systemctl --user daemon-reload
run systemctl --user enable backend.service
# restart, not start: on a re-run the running process still holds the old code.
run systemctl --user restart backend.service

# --- the pacman hook, which runs as root from copies outside the clone -------------------
if $hook; then
    say "Installing the pacman hook"
    run sudo install -d -m 755 "$hook_bin" "$(dirname "$hook_path")"
    run sudo install -m 755 "$repository_path/pacman_post_transaction.py" "$hook_bin/pacman-redis-updates"
    run sudo install -m 644 "$repository_path/update_count.py" "$hook_bin/update_count.py"
    run sudo install -m 644 "$repository_path/subprocess_safe.py" "$hook_bin/subprocess_safe.py"
    run sudo install -m 644 "$repository_path/redis-updates.hook" "$hook_path"
fi

if $development; then
    say "Arming the pre-commit gate"
    run "$repository_path/hooks/enable"
fi

# --- did it come up? ---------------------------------------------------------------------
if ! $dry_run; then
    sleep 3
    if systemctl --user is-active --quiet backend.service; then
        say "Done: backend.service is running"
        printf '    Watch the streams:  python %s/redis_debug.py   (needs python-rich: --dev)\n' "$repository_path"
        printf '    Follow the log:     journalctl --user -u backend -f\n'
    else
        say "backend.service did not stay up"
        journalctl --user -u backend.service -n 20 --no-pager >&2 || true
        exit 1
    fi
fi
