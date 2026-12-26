# Installation

Getting the service running on an Arch system, publishing to a local Redis.

## Disclaimer

This service polls system state and external APIs, then publishes the results to a Redis
database. Assume any of these can fail or behave unexpectedly. Treat
`~/.config/credentials.json` as sensitive — it holds an API token and, optionally, an OBS
WebSocket password.

## Dependencies

Install the server and the Python packages:

```bash
yay -S valkey python-redis python-schedule python-requests python-rich python-gobject python-obsws
```

`valkey` is the Redis-compatible server the streams are published into; every other package
provides one import. The full mapping is in [dependencies.md](dependencies.md), which
`helper/gendocs.py` checks against both the code and this command.

For the optional pacman hook, also install:

```bash
yay -S pacman-contrib
```

An access token from [https://ipinfo.io](https://ipinfo.io) is required by the `location`
job. Everything else works without configuration.

## Configuration

The service reads its endpoints from environment variables (defaults shown):

```bash
BACKEND_REDIS_HOST=localhost
BACKEND_REDIS_PORT=6379
BACKEND_REDIS_DB=1
BACKEND_OBS_HOST=localhost
BACKEND_OBS_PORT=4455
```

Consumers read the same `BACKEND_REDIS_*` variables, so change them in one place and both
sides follow.

To override them persistently, put them in `~/.config/backend.env`, one `KEY=VALUE` per line
— the systemd unit picks the file up automatically and ignores it if absent.

Two more exist for the `claude_usage` job, and neither normally needs setting:
`BACKEND_CLAUDE_USAGE_URL` and `BACKEND_CLAUDE_CREDENTIALS`.

### Credentials

Copy the template and fill in the values:

```bash
cp credentials.template.json ~/.config/credentials.json
```

| Field | Required | Description |
|---|---|---|
| `IPINFO_TOKEN` | for `location` | Token from [ipinfo.io](https://ipinfo.io) |
| `OBS_PASSWORD` | no | OBS WebSocket password; leave empty to connect without authentication |

A missing file is not an error: the jobs that need a credential report their own absence of
one, and the other six streams are unaffected.

## Service Installation

Clone the repository and install the user-level systemd unit:

```bash
cd ~/repositories
git clone https://github.com/yths/yths.backend-service.git
cd yths.backend-service
mkdir -p ~/.local/share/systemd/user
cp backend.service ~/.local/share/systemd/user/
systemctl --user enable --now backend
```

The unit runs `monitor.py` out of the clone, so the clone is not disposable — editing a file
here changes what the service does at its next restart.

Check that it publishes:

```bash
systemctl --user status backend
python helper/inspect_redis.py
```

## Pacman Hook (Arch Only)

The optional `PostTransaction` hook refreshes the outstanding-updates count the moment a
transaction ends, instead of waiting up to an hour for the next tick of `jobs/updates.py`. It
needs `pacman-contrib` (for `checkupdates`) and `yay`.

The hook runs as root, so it gets a root-owned copy of the four modules it needs rather than
running out of a user's home directory:

```bash
sudo install -Dm 755 helper/pacman_post_transaction.py /usr/local/lib/yths.backend-service/helper/pacman_post_transaction.py
sudo install -Dm 644 -t /usr/local/lib/yths.backend-service/jobs jobs/updates.py
sudo install -Dm 644 -t /usr/local/lib/yths.backend-service/shared shared/publish.py shared/subprocess_safe.py shared/update_count.py
sudo ln -sfn /usr/local/lib/yths.backend-service/helper/pacman_post_transaction.py /usr/local/bin/pacman-redis-updates
sudo install -Dm 644 redis-updates.hook /etc/pacman.d/hooks/redis-updates.hook
```

The layout under `/usr/local/lib/` mirrors the repository, so the script finds its imports
the same way in both places — it resolves its own path through the symlink and adds the
directory above it to `sys.path`.

The script drops privileges before counting: it re-execs itself through `runuser` as the
lowest-UID regular user (UID 1000–59999 with a real login shell), since `checkupdates` and
`yay -Qua` both refuse to run as root. Redis is reached with the same `BACKEND_REDIS_*`
variables as the service.

The installed copies are snapshots — re-run the commands above after changing any of those
four files.

## Uninstalling

```bash
systemctl --user disable --now backend
rm ~/.local/share/systemd/user/backend.service
sudo rm -f /etc/pacman.d/hooks/redis-updates.hook /usr/local/bin/pacman-redis-updates
sudo rm -rf /usr/local/lib/yths.backend-service
```

The streams stay in Redis until they expire or the database is flushed; `redis-cli -n 1
FLUSHDB` clears them.
