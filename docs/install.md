# Installation

`./install.sh` performs every step below on Arch Linux. Follow this document to install by
hand, on another distribution, or to see what the script does.

The service polls system state and a few external APIs and writes the results to Redis.
Treat `~/.config/credentials.json` as sensitive: it holds an API token and, optionally, the
OBS WebSocket password and the secret of a Withings application.

## 1. Clone

Clone into `~/repositories/`, where the systemd unit expects the clone. Anywhere else works
with `./install.sh`, which rewrites the unit's path; by hand, edit the two paths in
`backend.service` before copying it in step 5.

```bash
git clone https://github.com/yths/yths.backend-service.git ~/repositories/yths.backend-service
cd ~/repositories/yths.backend-service
```

## 2. Install the Packages

Install the `runtime` group of [setup.toml](../setup.toml), and `hook` if you want the
pacman hook in step 6. `python-schedule` and `python-obsws` are in the AUR:

```bash
yay -S --needed valkey python-redis python-requests python-schedule python-gobject python-obsws python-websocket-client
yay -S --needed pacman-contrib
```

On another distribution, install a Redis-compatible server and the Python packages
`redis`, `requests`, `schedule`, `PyGObject`, `obsws-python` and `websocket-client` for the
system interpreter the unit runs, `/usr/bin/python3`. The `updates` stream counts with the
distribution's own package manager: pacman on Arch and its derivatives, apt on Debian and
Ubuntu and theirs, dnf on Fedora and RHEL and theirs. Anywhere else it publishes `null`, not
a count.

Everything else the streams read is optional, and a stream without its program stays at an
empty or default value: the end of [setup.toml](../setup.toml) lists which stream each one
feeds.

Check that the interpreter sees them:

```bash
/usr/bin/python3 -c 'import monitor'
```

## 3. Start the Redis Server

```bash
sudo systemctl enable --now valkey.service
```

## 4. Add the Credentials

```bash
install -m 600 credentials.template.json ~/.config/credentials.json
```

Then edit `~/.config/credentials.json`:

| Field | Required | Description |
|---|---|---|
| `IPINFO_TOKEN` | for `location` | Token from [ipinfo.io](https://ipinfo.io); without it the `location` stream stays empty |
| `OBS_PASSWORD` | no | OBS WebSocket password; leave empty to connect without authentication |
| `WITHINGS_CLIENT_ID`, `WITHINGS_CLIENT_SECRET` | for `withings` | The application registered in [step 8](#8-sign-in-to-withings-optional); without them the `withings` stream says `not_configured` |

The service reads the file once at start. Restart it after an edit:

```bash
systemctl --user restart backend
```

## 5. Install the Service

```bash
mkdir -p ~/.local/share/systemd/user
cp backend.service ~/.local/share/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now backend
```

Check it is publishing:

```bash
journalctl --user -u backend -n 20
redis-cli -n 1 --scan
```

## 6. Install the Pacman Hook (Arch only)

Without the hook the `updates` stream refreshes hourly. With it, it refreshes after every
pacman transaction.

```bash
sudo install -d -m 755 /usr/local/bin /etc/pacman.d/hooks
sudo install -m 755 pacman_post_transaction.py /usr/local/bin/pacman-redis-updates
sudo install -m 644 update_count.py /usr/local/bin/update_count.py
sudo install -m 644 subprocess_safe.py /usr/local/bin/subprocess_safe.py
sudo install -m 644 redis-updates.hook /etc/pacman.d/hooks/redis-updates.hook
```

The installed copies are snapshots: re-run these commands, or `./install.sh`, after changing
any of the three Python files.

pacman runs the hook as root, and the commands that count updates refuse root, so the hook
hands over to the first regular user: the lowest UID between `UID_MIN` and `UID_MAX` of
`/etc/login.defs` that has a login shell.

## 7. Sign In to Scalable (optional)

The `portfolio` stream reads a Scalable Capital broker portfolio through the official
[Scalable CLI](https://github.com/ScalableCapital/scalable-cli), `sc`. Without it the stream
says `not_installed` and everything else works.

Enable **Profile → Security → Agentic Investing** on the Scalable web platform. Then download
the Linux tarball for your architecture from the CLI's
[latest release](https://github.com/ScalableCapital/scalable-cli/releases/latest), check it
as its `public-docs/verify-releases.md` describes, and put the binary where the service finds
it:

```bash
sudo install -m 755 <extracted-directory>/sc /usr/local/bin/sc
```

Sign in, in a browser. `--local-read-only` makes `sc` refuse every command that writes, such
as an order, for as long as the session lasts:

```bash
sc login --local-read-only
sc broker overview
```

If the account has more than one broker portfolio, `sc broker portfolios` lists them and
`sc broker context select --portfolio-id <PORTFOLIO_ID>` picks the one to record.

Scalable ends every session seven days after its login. The stream then says
`login_required` until you run `sc login --local-read-only` again; the next sample, at most
five minutes later, picks the new session up without a restart.

`sc` keeps its session in the desktop keyring, which the service reaches as a systemd user
unit. Where there is no keyring the stream says `keyring_unavailable`: set
`session_backend = "file"` under `[auth]` in `~/.config/scalable-cli/config.toml` and sign in
again.

## 8. Sign In to Withings (optional)

The `withings` stream reads the measurements of a Withings account — weight, body
composition, blood pressure — through the
[Withings public API](https://developer.withings.com/). Without it the stream says
`not_configured` and everything else works.

Register an application at the
[Withings developer dashboard](https://developer.withings.com/dashboard/), in the `dev`
environment, with this callback URL:

```text
http://localhost:8642/
```

Put the client id and the secret the dashboard shows into `~/.config/credentials.json`, as
`WITHINGS_CLIENT_ID` and `WITHINGS_CLIENT_SECRET`. Then sign in, in a browser on this
machine, and restart the service so that it reads the credentials:

```bash
python3 withings_login.py
systemctl --user restart backend
```

The script opens the page on which you agree, waits on the callback address for the answer
and stores the tokens in `~/.local/state/yths.backend-service/withings.json`. Treat that
file as sensitive: it is read access to the account's measurements.

Where the callback has to be on another host, register that address instead and pass it.
The script then asks for the address the browser ends up at, which holds a code that is good
for 30 seconds:

```bash
python3 withings_login.py --redirect-uri https://example.org/callback
```

The service renews the login itself. Should the stream say `login_required`, run
`withings_login.py` again; the next sample, at most ten minutes later, picks the new login
up without a restart.

The stream starts with the account as it stands. To put the measurements of the years
before in, see [tips.md](tips.md#give-the-withings-stream-its-past).

## Configuration

The service reads its endpoints from environment variables. The defaults:

```bash
BACKEND_REDIS_HOST=localhost
BACKEND_REDIS_PORT=6379
BACKEND_REDIS_DB=1
BACKEND_OBS_HOST=localhost
BACKEND_OBS_PORT=4455
```

Each stream keeps its newest 86 400 entries, and `health` 8 640. `BACKEND_STREAM_MAXLEN` sets
the number for every stream and `BACKEND_STREAM_MAXLEN_<STREAM>` for one, which wins:

```bash
BACKEND_STREAM_MAXLEN_PORTFOLIO=1000000
```

Redis holds every entry in memory, so a larger number costs memory for as long as the stream
is that full.

`BACKEND_SCALABLE_CLI` has no default: it is the path of the Scalable CLI when `sc` is not on
the unit's `PATH`, or when `sc` there is another program of that name.

To override one, put `KEY=VALUE` lines in `~/.config/backend.env`. The unit reads that file
when it exists, and the pacman hook and `redis_debug.py` honour the same `BACKEND_REDIS_*`
variables from their environment.

## Update

```bash
git pull
./install.sh
```

The script restarts the service, which otherwise keeps running the code it started with,
and refreshes the hook's copies.

## Uninstall

```bash
./install.sh --uninstall
```

This stops and removes the service and the hook. The packages, the Redis data, your
credentials and the clone stay.
