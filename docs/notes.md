# Notes

## Redis Stream Schemas

Each stream stores entries with a single `measurement` field containing a JSON object. All streams are capped at ~86 400 entries (≈ 24 h of 1 Hz data) via `XADD ... MAXLEN ~`. Each is written by the module of the same name under `jobs/`.

This table is the contract clients code against. A stream that cannot be measured still publishes, with the defaults shown, so a client can tell "nothing there" from "service down" by the age of the newest entry; `location` is the one exception, below.

| Stream         | Frequency               | Payload keys                                                                                                       |
| -------------- | ----------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `bluetooth`    | 1 s                     | map of `<MAC>` → `{ "capacity": <int>\|"Unknown" }`                                                                |
| `power_supply` | 1 s (`tlp` every 60 s)  | `grid: bool`; `batteries: { <name>: { capacity: str, status: str, energy_now_wh, energy_full_wh, energy_full_design_wh, health (% of design), cycle_count, power_w, seconds_left (to empty, or to the end threshold while charging), charge_start_threshold, charge_end_threshold, technology, model } }`, each number `null` where the driver has no file; `tlp: { enabled: bool, profile: str, power_source: str } \| null` |
| `backlight`    | 1 s                     | `devices: { <name>: { brightness: int, max_brightness: int } }`, raw values from `/sys/class/backlight` (`actual_brightness` where the driver has it); empty without a backlight |
| `audio`        | 1 s                     | `muted: bool`, `volume: int`, `active_sink: str?` (description of the sink currently RUNNING; omitted if pactl is unavailable or no sink is RUNNING and no default exists) |
| `broadcast`    | 1 s                     | `streaming: bool`, `obs: bool` (OBS is running and its WebSocket answered)                                         |
| `vpn`          | 10 s                    | `connected: bool`, `country: str`, `city: str`                                                                     |
| `updates`      | hourly (+ pacman hook)  | `outstanding_updates: int`                                                                                         |
| `claude_usage` | 30 s (endpoint every 5 min) | `available: bool`; when false only `reason: str` (`no_config`, `no_cache`, `bad_response`, `other_account`, `token_rejected`). When true: `limits: [{ kind, percent, severity, resets_at, resets_in, … }]`, `five_hour` and `seven_day` windows (`utilization`, `resets_at`, `resets_in`), `extra_usage`, `fetched_at: str`, `age: int` (seconds), `stale: bool` |
| `location`     | hourly at xx:30         | `latitude: float`, `longitude: float`, `ip_address: str`, `timezone: str`, `sunrise: str`, `sunset: str`, `vpn: bool` (a VPN tunnel was up during the lookup, so the position is the exit server's) |

### Battery detail without root

`tlp-stat -b` shows battery health, cycle count and charge thresholds, but it needs root and this service runs as the user. Every figure it prints for a battery comes from `/sys/class/power_supply/BAT*`, so `jobs/power_supply.py` reads those files directly. Batteries that report charge (µAh) rather than energy are converted at the present voltage. The only TLP command used is `tlp-stat -s`, which needs no root and is the one source for the active profile. It runs once a minute, and `power_supply` carries the last result; `tlp` is `null` where TLP is not installed.

### Where `claude_usage` comes from

Claude Code fetches the account's plan limits from `GET https://api.anthropic.com/api/oauth/usage` and caches the last response in its global config, `~/.claude.json` (or `$CLAUDE_CONFIG_DIR/.claude.json`), under `cachedUsageUtilization`. It only fetches when its usage view is opened, so that cache alone is often hours old. `jobs/claude_usage.py` therefore asks the endpoint itself, at most every five minutes, with the access token Claude Code stores in `~/.claude/.credentials.json` and the `anthropic-beta: oauth-2025-04-20` header Claude Code sends. It publishes whichever of its answer and Claude Code's cache is newer, through the same code, so the payload is the same either way.

The endpoint is undocumented, so the live source is allowed to fail. A refused token (401/403) is not sent again until the credentials file holds a different one; a 429 waits for `Retry-After`; anything else waits 15 minutes. Meanwhile the cache stands in, and `stale` is set once the newest reading is more than 15 minutes old or a window has reset since.

A refused token is the one failure a person has to mend. While the credentials file still holds it and no reading is current, the payload is `available: false` with `token_rejected`, where every other failure of the live source leaves a `stale` reading. The other reasons mend themselves, `other_account` included: the next answer of the endpoint is for the login the token belongs to, and replaces the figures of the previous one.

The token is only read, never refreshed. OAuth refresh rotates the refresh token, so refreshing here would sign Claude Code out. A token within a minute of expiry is left for Claude Code to refresh while it runs; with no Claude Code session open, readings fall back to the cache and turn stale. Nothing is written to Claude Code's files, and only usage figures are published: neither the token nor the account details stored beside the cache leave the module.

### Why `broadcast` and not `stream`

`stream` already names the transport every entry travels on, so a stream called `stream` made `read_measurement(r, "stream")` say two different things in one line. Clients read `broadcast` and fall back to `stream`, the name older versions of this service publish; a key one of those left behind is cleared with `redis-cli -n 1 DEL stream`.

### Why `location` publishes nothing on failure

Its payload is composite — a position, its timezone and that place's sunrise and sunset come from two different APIs — and a partial one would put a client's day/night switch at the wrong time. On any failure the job logs and publishes nothing, leaving the previous entry standing. The ipinfo token travels in an `Authorization` header rather than the URL, where request and proxy logs would record it.

## Scheduling and Concurrency

`monitor.py` uses `schedule` to run each job on its own cadence. Every job runs in its own daemon thread behind a per-job lock: a tick that arrives while the previous run of the same job is still in flight is dropped, so a slow job can neither pile up threads nor delay the others. An exception inside a job is logged with its traceback and the scheduler carries on.

The VPN job derives its `connected` signal from the presence of a `/sys/class/net/<iface>` directory rather than from network activity — this is cheap, race-free, and avoids touching the VPN client process.

## Reliability

`subprocess_safe.py` wraps subprocess invocations with a uniform timeout, output-capture, and exception policy so that one misbehaving external command can't hang the scheduler. The pacman hook also uses this wrapper.

The OBS connection is opened and closed on every tick, so OBS starting, stopping or changing its password is picked up without a restart. OBS closed degrades silently to `streaming: false, obs: false`; OBS refusing the connection — usually a wrong `OBS_PASSWORD` — degrades the same way and is logged once, not every second.

Missing credentials, or a `credentials.json` that does not parse, disable the jobs that need them rather than stopping the service. A missing system D-Bus disables the `bluetooth` job the same way. Only an unreachable Redis at start stops it, and systemd restarts it.

## Relation to Clients

Streams are theme-agnostic and contain no presentation logic. Clients (e.g. qtile widgets in [yths.dot-files](https://github.com/yths/yths.dot-files)) read whichever streams they want and apply their own theme to the rendered output; there, each widget module is named after the stream it reads, as each job module is here. The 1 Hz streams are designed for live status indicators.
