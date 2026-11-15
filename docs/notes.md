# Notes

## Redis Stream Schemas

Each stream stores entries with a single `measurement` field containing a JSON object. All streams are capped at ~86 400 entries (≈ 24 h of 1 Hz data) via `XADD ... MAXLEN ~`.

| Stream         | Frequency               | Payload keys                                                                                                       |
| -------------- | ----------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `bluetooth`    | 1 s                     | map of `<MAC>` → `{ "capacity": <int>\|"Unknown" }`                                                                |
| `power_supply` | 1 s (`tlp` every 60 s)  | `grid: bool`; `batteries: { <name>: { capacity: str, status: str, energy_now_wh, energy_full_wh, energy_full_design_wh, health (% of design), cycle_count, power_w, seconds_left (to empty, or to the end threshold while charging), charge_start_threshold, charge_end_threshold, technology, model } }`, each number `null` where the driver has no file; `tlp: { enabled: bool, profile: str, power_source: str } \| null` |
| `audio`        | 1 s                     | `muted: bool`, `volume: int`, `active_sink: str?` (description of the sink currently RUNNING; omitted if pactl is unavailable or no sink is RUNNING and no default exists) |
| `stream`       | 1 s                     | `streaming: bool`, `obs: bool`                                                                                     |
| `vpn`          | 10 s                    | `connected: bool`, `country: str`, `city: str`                                                                     |
| `updates`      | hourly (+ pacman hook)  | `outstanding_updates: int`                                                                                         |
| `claude_usage` | 30 s                    | `available: bool`; when false only `reason: str` (`no_config`, `no_cache`, `bad_response`, `other_account`). When true: `limits: [{ kind, percent, severity, resets_at, resets_in, … }]`, `five_hour` and `seven_day` windows (`utilization`, `resets_at`, `resets_in`), `extra_usage`, `fetched_at: str`, `age: int` (seconds), `stale: bool` |
| `location`     | hourly at xx:30         | `latitude: float`, `longitude: float`, `ip_address: str`, `timezone: str`, `sunrise: str`, `sunset: str`, `vpn: bool` (a VPN tunnel was up during the lookup, so the position is the exit server's) |

### Battery detail without root

`tlp-stat -b` shows battery health, cycle count and charge thresholds, but it needs root and this service runs as the user. Every figure it prints for a battery comes from `/sys/class/power_supply/BAT*`, so `power_status.py` reads those files directly. Batteries that report charge (µAh) rather than energy are converted at the present voltage. The only TLP command used is `tlp-stat -s`, which needs no root and is the one source for the active profile. It runs once a minute, and `power_supply` carries the last result; `tlp` is `null` where TLP is not installed.

### Where `claude_usage` comes from

Claude Code fetches the account's plan limits itself and caches the last response in its global config, `~/.claude.json` (or `$CLAUDE_CONFIG_DIR/.claude.json`), under `cachedUsageUtilization`. `claude_usage.py` reads that cache instead of calling the endpoint Claude Code calls. That endpoint is undocumented, and calling it would mean a second process holding the account's OAuth token. The cost is that a reading is only as fresh as Claude Code's last fetch: `stale` is set when that fetch is more than 15 minutes old, or when a window has reset since. Only usage figures are published; the account details stored beside the cache are not.

## Scheduling and Concurrency

`monitor.py` uses `schedule` to run each job on its own cadence. Jobs that perform I/O against external services (OBS WebSocket, ipinfo.io) run inside threads and protect against overlap via a per-job lock, so a slow tick never blocks the next one.

The VPN job derives its `connected` signal from the presence of a `/sys/class/net/<iface>` directory rather than from network activity — this is cheap, race-free, and avoids touching the VPN client process.

## Reliability

`subprocess_safe.py` wraps subprocess invocations with a uniform timeout, output-capture, and exception policy so that one misbehaving external command can't hang the scheduler. The pacman hook also uses this wrapper.

The OBS connection is re-established lazily on each tick if the previous attempt failed, so leaving OBS closed (or not authenticated) degrades cleanly to `streaming: false, obs: false` instead of crashing the job.

## Relation to Clients

Streams are theme-agnostic and contain no presentation logic. Clients (e.g. qtile widgets in [yths.dot-files](https://github.com/yths/yths.dot-files)) subscribe to whichever streams they want and apply their own theme to the rendered output. The `audio` and `stream` streams in particular are designed for live status indicators.
