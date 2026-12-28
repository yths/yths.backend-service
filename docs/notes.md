# Notes

## Redis Stream Schemas

Each stream stores entries with a single `measurement` field containing a JSON object. Each stream is capped via `XADD ... MAXLEN ~`, at ~86 400 entries (≈ 24 h of 1 Hz data) unless [configured otherwise](install.md#configuration); `health` keeps 8 640, a day of it. Each is written by the module of the same name under `jobs/`.

This table is the contract clients code against. A stream that cannot be measured still publishes, with the defaults shown, so a client can tell "nothing there" from "service down" by the age of the newest entry; `location`, `portfolio` and `withings` are the three exceptions, below, and `health` says whether their jobs still run.

| Stream         | Frequency               | Payload keys                                                                                                       |
| -------------- | ----------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `activity`     | 1 s (timeouts every 60 s) | `available: bool`; when false only `reason: str` (`no_display`, `wayland`, `not_installed`, `error`). When true: `idle: int` (seconds since the last input), `screensaver: { timeout: int, cycle: int } \| null` and `dpms: { enabled: bool, standby: int, suspend: int, off: int } \| null` (seconds of idling until each sets in, `0` for never; `null` where `xset` is missing or lists none) |
| `bluetooth`    | 1 s                     | map of `<MAC>` → `{ "name": str, "capacity": <int>\|"Unknown" }`, connected devices only; the name is the one its owner gave the device, else the device's own |
| `power_supply` | 1 s (`tlp` every 60 s)  | `grid: bool`; `batteries: { <name>: { capacity: str, status: str, energy_now_wh, energy_full_wh, energy_full_design_wh, health (% of design), cycle_count, power_w, seconds_left (to empty, or to the end threshold while charging), charge_start_threshold, charge_end_threshold, technology, model } }`, each number `null` where the driver has no file; `tlp: { enabled: bool, profile: str, power_source: str } \| null` |
| `backlight`    | 1 s                     | `devices: { <name>: { brightness: int, max_brightness: int } }`, raw values from `/sys/class/backlight` (`actual_brightness` where the driver has it); empty without a backlight |
| `audio`        | 1 s                     | `muted: bool`, `volume: int`, `active_sink: str?` (description of the sink currently RUNNING; omitted if pactl is unavailable or no sink is RUNNING and no default exists) |
| `broadcast`    | 1 s                     | `streaming: bool`, `obs: bool` (OBS is running and its WebSocket answered)                                         |
| `vpn`          | 10 s                    | `connected: bool`, `country: str`, `city: str`                                                                     |
| `updates`      | hourly (+ pacman hook)  | `outstanding_updates: int\|null` (`null`: not known, because the distribution's package manager is none of pacman, apt and dnf, or could not be run) |
| `claude_usage` | 30 s (endpoint every 5 min) | `available: bool`; when false only `reason: str` (`no_config`, `no_cache`, `bad_response`, `other_account`, `token_rejected`). When true: `limits: [{ kind, percent, severity, resets_at, resets_in, … }]`, `five_hour` and `seven_day` windows (`utilization`, `resets_at`, `resets_in`), `extra_usage`, `fetched_at: str`, `age: int` (seconds), `stale: bool` |
| `portfolio`    | 5 min                   | `available: bool`; when false only `reason: str` (`not_installed`, `login_required`, `keyring_unavailable`, `no_portfolio_selected`, `bad_response`, `error`). When true: `total: float`, `securities: float\|null`, `crypto: float\|null` (euros), `valued_at: str\|null` (UTC, the broker's valuation time), `returns: { <timeframe>: float\|null }` (absolute return in euros; timeframes as the broker names them, lower-cased: `intraday`, `two_days`, `one_week`, `one_month`, `three_months`, `six_months`, `year_to_date`, `one_year`, `max`); `backfilled: true` on an entry put in afterwards from the broker's history, absent otherwise |
| `withings`     | on a new measurement (asked every 10 min) | `available: bool`; when false only `reason: str` (`not_configured`, `login_required`, `bad_response`, `error`). When true: `measured_at: str\|null` (UTC, the newest measurement), `metrics: { <metric>: { value: float, measured_at: str } }`, the newest value of every metric the account has, each with the time it was measured; `backfilled: true` on an entry put in afterwards from the account's history, absent otherwise |
| `health`       | 10 s                    | `jobs: { <job>: { interval: int (seconds between runs), last_success: str\|null (UTC), age: int (seconds since the last success, or since the service started while there is none) } }`; a job is named after its stream, and `power_supply.refresh_tlp` and `activity.refresh_session` are the two that are not streams |
| `location`     | on a network change, else hourly | `latitude: float`, `longitude: float`, `ip_address: str`, `timezone: str`, `sunrise: str`, `sunset: str`, `vpn: bool` (a VPN tunnel was up during the lookup, so the position is the exit server's) |

### Where `activity` comes from

`xprintidle` gives the time since the last key press or pointer movement, and `xset q` the times after which the screensaver and the monitor's power saving set in. Both ask the X server, so the stream is for X11 sessions. XWayland would answer as well, but it counts only the input that reaches X programs and would report somebody typing in a Wayland window as idle, so a Wayland session is published as `wayland`.

The service starts with the login, before X, so its own environment names no display. `jobs/activity.py` asks the user's systemd for it once a minute, which also follows a display that changes. The session has to tell systemd, which many X11 setups do at login. Where the stream stays at `no_display` under X, [tips.md](tips.md#give-the-activity-stream-its-display) has the command.

### Battery detail without root

`tlp-stat -b` shows battery health, cycle count and charge thresholds, but it needs root and this service runs as the user. Every figure it prints for a battery comes from `/sys/class/power_supply/BAT*`, so `jobs/power_supply.py` reads those files directly. Batteries that report charge (µAh) rather than energy are converted at the present voltage. The only TLP command used is `tlp-stat -s`, which needs no root and is the one source for the active profile. It runs once a minute, and `power_supply` carries the last result; `tlp` is `null` where TLP is not installed.

### Where `claude_usage` comes from

Claude Code fetches the account's plan limits from `GET https://api.anthropic.com/api/oauth/usage` and caches the last response in its global config, `~/.claude.json` (or `$CLAUDE_CONFIG_DIR/.claude.json`), under `cachedUsageUtilization`. It only fetches when its usage view is opened, so that cache alone is often hours old. `jobs/claude_usage.py` therefore asks the endpoint itself, at most every five minutes, with the access token Claude Code stores in `~/.claude/.credentials.json` and the `anthropic-beta: oauth-2025-04-20` header Claude Code sends. It publishes whichever of its answer and Claude Code's cache is newer, through the same code, so the payload is the same either way.

The endpoint is undocumented, so the live source is allowed to fail. A refused token (401/403) is not sent again until the credentials file holds a different one; a 429 waits for `Retry-After`; anything else waits 15 minutes. Meanwhile the cache stands in, and `stale` is set once the newest reading is more than 15 minutes old or a window has reset since.

A refused token is the one failure a person has to mend. While the credentials file still holds it and no reading is current, the payload is `available: false` with `token_rejected`, where every other failure of the live source leaves a `stale` reading. The other reasons mend themselves, `other_account` included: the next answer of the endpoint is for the login the token belongs to, and replaces the figures of the previous one.

The token is only read, never refreshed. OAuth refresh rotates the refresh token, so refreshing here would sign Claude Code out. A token within a minute of expiry is left for Claude Code to refresh while it runs; with no Claude Code session open, readings fall back to the cache and turn stale. Nothing is written to Claude Code's files, and only usage figures are published: neither the token nor the account details stored beside the cache leave the module.

### Where `portfolio` comes from

`jobs/portfolio.py` runs `sc broker overview --include-year-to-date --json`, the official [Scalable CLI](https://github.com/ScalableCapital/scalable-cli), and publishes the valuation and the returns it answers with. `sc` reports an absolute return per timeframe and no percentage, so neither does the stream. Only that one command is ever run, and it only reads; the account and portfolio ids in its answer are not published.

The stream is the record of the portfolio. Every entry with `available: true` and no `backfilled` is one fresh answer, and nothing else is written as one: a failure that mends itself — no network, a timeout, a rate limit — publishes nothing and leaves the last reading standing, so a client takes the age of the newest entry as the age of the figure. At one entry every five minutes the stream cap holds about 300 days, and valkey's snapshots carry it across restarts. The cap trims the oldest entries first, and those are the backfilled days; `BACKEND_STREAM_MAXLEN_PORTFOLIO` [raises it](install.md#configuration) for a record that is to reach further.

The record starts on the day the service first ran. `backfill_portfolio.py` puts the days before that in, from `sc broker chart --timeframe max --json`: one entry a day since the portfolio was opened, each at the time the broker valued it. Such an entry carries `backfilled: true`, because it is the broker's later account of the day and not an answer given on it, and it holds less: `total`, and `max` as the only return, the return up to that day; `securities` and `crypto` are `null`. The two accounts do not agree to the cent — for the same close the chart's valuation was about 0.03 % above the overview's total — so the value takes a small step where the past meets the record. What was paid in, the total less the `max` return, is the same in both.

A stream takes entries in the order of their ids only, so the script deletes the stream and writes it again, the past first and then every entry the service wrote, each with its id and fields. That is one transaction, which starts over if the service writes in the meantime. Only days before the service's first reading are put in, and running it again replaces what it put in before. A client that has read the stream up to its newest id sees none of this until it reads from the start again.

A failure somebody has to mend is published, and logged once when it starts. `login_required` is the regular one. `sc login` is a device-code flow completed in a browser, and the session it creates ends seven days later at the latest, whatever happens in between; it also ends after 24 hours without a request, which sampling every five minutes rules out while the machine is on. `no_portfolio_selected` means the account has several broker portfolios and `sc broker context select` has not picked one. `error` is an error code of `sc` this service has no reason for; the journal has the code and `sc`'s message.

Scalable publishes no rate limits. `sc` does not retry a rate-limited request, so the job waits for as long as the answer says, or 15 minutes where it does not say.

### Where `withings` comes from

`jobs/withings.py` asks `Measure - Getmeas` of the [Withings public API](https://developer.withings.com/) for the measure groups stored since its last answer: one group per weigh-in, per blood pressure reading. It reads with the scope `user.metrics`, which is measurements and nothing else. Steps and sleep are other endpoints under other scopes, and are not recorded. A group a shared device could not attribute to its user is left out, and so is a goal. The user id and the device ids in an answer are not published.

An entry is the state and not the event. `metrics` holds the newest value of every metric the account has, each with its own `measured_at`, so the newest entry alone says both the weight and the blood pressure although they were taken on different days. An entry is written when a measurement changes that state, which makes the stream the record of every measurement as well. An entry's id is when the service learned of the measurement, which is after the device synchronised and up to ten minutes more; `measured_at` is when it was taken. A measurement that arrives late, older than the one known for its metric, gets no entry.

| Metric | Unit |
| --- | --- |
| `weight`, `fat_mass`, `fat_free_mass`, `muscle_mass`, `bone_mass`, `hydration`, `extracellular_water`, `intracellular_water` | kg |
| `fat_ratio`, `spo2` | % |
| `height` | m |
| `systolic`, `diastolic` | mmHg |
| `heart_rate` | bpm |
| `temperature`, `body_temperature`, `skin_temperature` | °C |
| `pulse_wave_velocity` | m/s |

`METRICS` in the module names the rest of what Withings documents, in the unit Withings gives it. A type added since is published as `type_<number>`. A body scan measures fat, fat-free and muscle mass per limb as well, and those are named for the part: `muscle_mass_left_arm`.

The job asks every ten minutes, one request each time, which is as often as Withings wants an account asked. A failure that mends itself — no network, a rate limit — publishes nothing.

The login is the service's own. `withings_login.py` signs in once, in a browser, through the OAuth 2 authorization-code flow of an application registered with Withings, and stores an access token of three hours and a refresh token of a year in `~/.local/state/yths.backend-service/withings.json`, readable by its owner alone. A refresh replaces both tokens, so the job rewrites that file every three hours, and the login lasts for as long as the service runs once a year. The job and the two scripts take a lock on the file before they refresh: two refreshes of one token would leave one process with a token that no longer works.

`not_configured` means `~/.config/credentials.json` lacks the application's id or secret. `login_required` means there are no tokens yet, or Withings refused them: access was withdrawn in the account, or the machine was off for a year. A refused refresh token is tried again once an hour, because Withings does not say which refusal is final. `error` is a status of the API this service has no reason for; the journal has the number.

The first sample on a new stream is one entry, the state after everything the account ever measured. `backfill_withings.py` puts the history in front of it: an entry for each past moment that changed the state, at the time it was measured, with `backfilled: true`. The stream is rewritten as [`portfolio`](#where-portfolio-comes-from) is, in one transaction, around every entry the service wrote.

### Why `broadcast` and not `stream`

`stream` already names the transport every entry travels on, so a stream called `stream` made `read_measurement(r, "stream")` say two different things in one line. Clients read `broadcast` and fall back to `stream`, the name older versions of this service publish; a key one of those left behind is cleared with `redis-cli -n 1 DEL stream`.

### What `health` says

The age of a stream's newest entry says how old a measurement is, not why. `location` and `portfolio` publish nothing while they have nothing new to say, and `updates` is an hour old when all is well, so a job that hangs or raises on every tick looks, for a long time, like one with nothing to report. `health` lists every scheduled job with the interval it runs at and the last time its `run` returned without raising. A job whose `age` is several times its `interval` has stalled; that comparison is the whole client side, because a job that has never succeeded ages from the start of the service.

A success is not a new measurement. A job that looked and found nothing to publish has succeeded, and so has one whose measurement could not be delivered because Redis was away. A job that is not scheduled — `bluetooth` without a system D-Bus — is not listed.

### When `location` is looked up

The position holds for as long as the machine stays on the network it was looked up on. The job therefore runs every 10 s and asks the two APIs seldom: once an hour, and when the network has changed. A change is any of the VPN tunnel coming up or going, the IPv4 default route in `/proc/net/route` moving to another interface or gateway, and the link under that route dropping and returning (`carrier_changes` in `/sys/class/net`), which is what waking up on another network looks like even where both hand out the same gateway address.

The lookup waits until the network has looked the same on two ticks in a row: a tunnel is up before traffic takes it, and a lookup in between would record the old position under the new `vpn` flag. A lookup that fails is tried again after 30 s, then after twice as long each time up to an hour, and at once when the network changes again. The hour is counted on the wall clock, so a machine that slept through it is due when it wakes.

### Why `location` publishes nothing on failure

Its payload is composite — a position, its timezone and that place's sunrise and sunset come from two different APIs — and a partial one would put a client's day/night switch at the wrong time. On any failure the job logs and publishes nothing, leaving the previous entry standing. The ipinfo token travels in an `Authorization` header rather than the URL, where request and proxy logs would record it.

## Layout

| Path | Holds |
|---|---|
| `monitor.py` | the entry point: reads configuration, schedules every job, runs until interrupted |
| `jobs/` | one module per Redis stream, named after it, each exposing `run` |
| `subprocess_safe.py`, `update_count.py`, `pacman_post_transaction.py` | the pacman hook and what it imports |
| `redis_debug.py` | a live terminal viewer for the streams |
| `backfill_portfolio.py`, `backfill_withings.py` | run by hand, once: put the past of a stream into it |
| `stream_rebuild.py` | what the backfill scripts share: writing a stream again with a past in it |
| `withings_login.py` | run by hand, once: signs the service in to a Withings account |
| `capture_preview.py`, `docs/preview/` | the README's picture and what draws it |
| `install.sh`, `setup.toml`, `backend.service`, `redis-updates.hook` | installation |
| `pyproject.toml`, `uv.lock`, `justfile`, `hooks/` | the checks and the environment they run in; the service itself uses neither |
| `stubs/` | types for the libraries that have none, read by mypy only |

The three hook modules stay at the repository root and import each other by bare name,
because `install.sh` — and `bootstrap.sh` in yths.dot-files — copy them flat into
/usr/local/bin. Moving or renaming one breaks the hook on every machine that installs it.

## Scheduling and Concurrency

`monitor.py` uses `schedule` to run each job on its own cadence. Every job runs in its own daemon thread behind a per-job lock: a tick that arrives while the previous run of the same job is still in flight is dropped, so a slow job can neither pile up threads nor delay the others. An exception inside a job is logged with its traceback and the scheduler carries on; a run that returns is reported to `health`.

The VPN job derives its `connected` signal from the presence of a `/sys/class/net/<iface>` directory rather than from network activity — this is cheap, race-free, and avoids touching the VPN client process.

## Reliability

`subprocess_safe.py` wraps subprocess invocations with a uniform timeout, output-capture, and exception policy so that one misbehaving external command can't hang the scheduler. The pacman hook also uses this wrapper.

The OBS connection is opened and closed on every tick, so OBS starting, stopping or changing its password is picked up without a restart. OBS closed degrades silently to `streaming: false, obs: false`; OBS refusing the connection — usually a wrong `OBS_PASSWORD` — degrades the same way and is logged once, not every second.

Missing credentials, or a `credentials.json` that does not parse, disable the jobs that need them rather than stopping the service. A missing system D-Bus disables the `bluetooth` job the same way. Only an unreachable Redis at start stops it, and systemd restarts it. A Redis that goes away later stops nothing: measurements are dropped until it is back, and the journal says so once when it is lost and once when it returns, not once per job per tick.

## Relation to Clients

Streams are theme-agnostic and contain no presentation logic. Clients (e.g. qtile widgets in [yths.dot-files](https://github.com/yths/yths.dot-files)) read whichever streams they want and apply their own theme to the rendered output; there, each widget module is named after the stream it reads, as each job module is here. The 1 Hz streams are designed for live status indicators. [tips.md](tips.md#read-a-stream-from-your-own-client) has the few lines a client in any other program needs.
