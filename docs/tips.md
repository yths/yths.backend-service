# Tips

## Inspect Live Streams with `redis_debug.py`

A live TUI lists every key in the configured Redis DB, refreshing once per second. Streams show length, age of the newest entry, and a preview of the latest payload — useful for verifying that the service is publishing what you expect.

```bash
python3 redis_debug.py
```

Keybindings:

- `q` (or `Ctrl+C`) — quit
- `?` / `h` — toggle the help panel

The tool honours the same `BACKEND_REDIS_*` environment variables as the service.

## Refresh the Updates Count On Demand

Outside of the hourly tick and the pacman hook, you can force-refresh the updates count by running the hook script directly as your user:

```bash
python3 pacman_post_transaction.py
```

This is the fastest way to verify that `checkupdates` and `yay -Qua` are wired up correctly without waiting for the next pacman transaction.

## Test the OBS Connection

If the `broadcast` stream stays at `obs: false` while OBS is open, the service is unable to reach the OBS WebSocket. Common causes:

- OBS isn't running, or the WebSocket plugin isn't enabled.
- `BACKEND_OBS_HOST` / `BACKEND_OBS_PORT` point at the wrong endpoint.
- `OBS_PASSWORD` in `~/.config/credentials.json` doesn't match OBS WebSocket's configured password (an empty string disables auth on both sides).

A refused connection is logged once, when it starts; tail the journal to see it:

```bash
journalctl --user -u backend -f
```

## Give the Activity Stream Its Display

If the `activity` stream stays at `no_display` in an X11 session, the session has not told systemd about its display. Run this in a terminal of that session, and add it to the start of your window manager to keep it; the stream follows within a minute:

```bash
systemctl --user import-environment DISPLAY XAUTHORITY
```

## Read a Stream from Your Own Client

Any Redis client in any language can read the streams; nothing here is specific to qtile.
The newest entry of a stream is its current state, and its `measurement` field is the JSON
object [notes.md](notes.md#redis-stream-schemas) lists for it. From a shell:

```bash
redis-cli -n 1 XREVRANGE vpn + - COUNT 1
```

From Python, with the age of the entry, which is the only sign that a job or the service has
stopped — an entry's id starts with the millisecond it was written at:

```python
import json
import time

import redis

r = redis.Redis(db=1)


def newest(stream):
    """The newest measurement of ``stream`` and its age in seconds, or ``None``."""
    entries = r.xrevrange(stream, count=1)
    if not entries:
        return None
    entry_id, fields = entries[0]
    age = time.time() - int(entry_id.split(b"-")[0]) / 1000
    return json.loads(fields[b"measurement"]), age
```

To be told of each new entry instead of asking, block on the stream. `$` means "from now":

```python
seen = "$"
while True:
    for _stream, entries in r.xread({"audio": seen}, block=5000):
        for seen, fields in entries:
            print(json.loads(fields[b"measurement"]))
```

Write the client so that it survives what the service does:

- Expect `None`: a stream does not exist until its job has run once.
- Treat a measurement several times older than its stream's frequency as no measurement.
  For `location`, `portfolio` and `withings`, which publish only when there is something to
  say, read their job's `age` in `health` instead.
- Ignore keys you do not know, and check `available` first on the streams that have it.

The qtile bar's reader, `configuration/qtile/shared/stream.py` in
[yths.dot-files](https://github.com/yths/yths.dot-files), is the same few lines with every
failure caught, for a client that must never raise.

## Run One Job by Hand

Every job is a `run` function that takes a Redis client, so one can be run once, in the
foreground, against a scratch database — useful when a stream looks wrong and the journal
says nothing:

```bash
BACKEND_REDIS_DB=15 python -c 'import monitor, jobs.audio; jobs.audio.run(monitor.connect_redis())'
redis-cli -n 15 XREVRANGE audio + - COUNT 1
redis-cli -n 15 FLUSHDB
```

## Run the Service in the Foreground

Stop the unit first, so two processes do not write the same streams:

```bash
systemctl --user stop backend
python monitor.py
```

`Ctrl+C` stops it; `systemctl --user start backend` hands back to systemd.

## Give the Portfolio Stream Its Past

The `portfolio` stream starts on the day the service first ran; the broker remembers the days before. With `sc` signed in:

```bash
python3 backfill_portfolio.py --dry-run   # what would change
python3 backfill_portfolio.py             # put the past in
python3 backfill_portfolio.py --remove    # take it out again
```

It rewrites the stream in one transaction while the service runs, and leaves every entry the service wrote as it is. Run it once; run it again after a stream was reset. [notes.md](notes.md#where-portfolio-comes-from) says what the entries it adds hold and how to tell them from the others.

## Give the Withings Stream Its Past

The `withings` stream starts with the account as it stood when the service first read it; Withings keeps every measurement before that. With `withings_login.py` run:

```bash
python3 backfill_withings.py --dry-run   # what would change
python3 backfill_withings.py             # put the past in
python3 backfill_withings.py --remove    # take it out again
```

It works as the portfolio's does, and adds an entry for each past measurement at the time it was taken. Run it once; run it again after a stream was reset. [notes.md](notes.md#where-withings-comes-from) says what the entries hold.

## Reset a Stream Without Restarting

Streams are capped, but you can clear one explicitly if you want a clean slate (e.g. after fixing a misbehaving job):

```bash
redis-cli -n 1 DEL bluetooth
```

The next tick of the relevant job will recreate the stream with a fresh first entry.

## Add a Stream

1. Add `jobs/<stream>.py` with a `run(r, ...)` that ends in `publish(r, "<stream>", ...)`.
   Keep the parsing in a pure function beside it, so a test can reach it without Redis.
2. Schedule it in `schedule_jobs` in `monitor.py`, through `every`, which also enters it in
   the `health` stream. Anything that can block — a subprocess, a socket — goes through
   `subprocess_safe.run` or carries its own timeout.
3. Document the payload in the stream table in [notes.md](notes.md#redis-stream-schemas). That table
   is the contract clients code against.
4. Add the packages it needs to [setup.toml](../setup.toml), or to its optional list if the
   stream degrades without them. A Python package also goes into `pyproject.toml`, with
   `uv add <package>`, for the checks to find it.
5. Stage an entry for it in `capture_preview.py`, with invented values, and run that script:
   the README pictures every stream, and a test fails while one is missing.

Renaming a stream or a payload key breaks every client that reads it. Clients deploy
separately, so a rename lands on the client side first, with a fallback to the old name,
and here second.
