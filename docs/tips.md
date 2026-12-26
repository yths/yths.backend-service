# Tips

## Watch the Streams Live

```bash
python helper/inspect_redis.py
```

A full-screen table of every key in the database, refreshed once a second: length, age of the
newest entry, and a preview of that entry's payload decoded the way a consumer decodes it.
This is the fastest way to answer "is the bar wrong, or is the backend?" — if the payload is
right here, the problem is downstream.

- `q` (or `Ctrl+C`) — quit
- `?` / `h` — toggle the help panel

It honours the same `BACKEND_REDIS_*` variables as the service.

## Read One Stream Without the TUI

```bash
redis-cli -n 1 XREVRANGE audio + - COUNT 1
```

That is exactly what a consumer does. `XLEN audio` says how many entries are being kept.

## Run a Job by Hand

Every job is importable and takes only its credentials, so a misbehaving one can be run in
isolation without touching Redis:

```bash
python -c 'import jobs.audio, json; print(json.dumps(jobs.audio.collect({}), indent=2))'
```

What it prints is exactly what would have been published. For a job that needs a credential,
pass it in the dictionary rather than editing `~/.config/credentials.json`.

## Refresh the Updates Count On Demand

```bash
python helper/pacman_post_transaction.py
```

Publishes the count immediately, outside the hourly tick and without a pacman transaction.
This is also how to check that `checkupdates` and `yay -Qua` are wired up correctly.

## Test the OBS Connection

If the `broadcast` stream stays at `obs: false`, the service cannot reach OBS WebSocket.
Common causes:

- OBS is not running, or the WebSocket plugin is not enabled.
- `BACKEND_OBS_HOST` / `BACKEND_OBS_PORT` point at the wrong endpoint.
- `OBS_PASSWORD` in `~/.config/credentials.json` does not match OBS WebSocket's configured
  password. An empty string means "no authentication" and must be empty on both sides.

The journal says which:

```bash
journalctl --user -u backend -f
```

Every log line is tagged with the job that emitted it, so `jobs.broadcast` filters to this
one.

## Reset a Stream

```bash
redis-cli -n 1 DEL bluetooth
```

The next tick of that job recreates the stream with a fresh first entry. Deleting a stream is
also how to clear one left behind by a rename — nothing removes the old key when a job starts
publishing under a new name.

## Change What a Job Costs

Each job declares its own cadence, in the module that owns the stream:

```python
def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    return scheduler.every(10).seconds
```

Editing that line is the whole change; `monitor.py` reads it and `docs/notes.md` regenerates
from it via `python helper/gendocs.py`.
