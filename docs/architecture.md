# Architecture

How a reading gets from the machine into a status bar: what runs, what it writes, and where
the boundaries are. Read this once after the README; the other documents in `docs/` assume
this picture.

## The Shape of the Service

```text
the machine
  /sys · D-Bus · pactl · nordvpn · OBS WebSocket · ipinfo.io · api.anthropic.com
       │
       ▼  one module per question, under jobs/
jobs/<stream>.py
       │  collect(credentials) → dict | None
       ▼
monitor.py                      # the scheduler: what runs when, and what to do when it fails
       │  shared/publish.py
       ▼  XADD <stream> measurement=<json> MAXLEN ~ <cap>
redis (or valkey), db 1
       │
       ▼  XREVRANGE <stream> COUNT 1
consumers — the qtile bar in yths.dot-files, or anything else
```

Every arrow but the last one is inside this repository. The last one is the contract, and it
is deliberately thin: one field, one JSON object, newest entry wins.

## Why a Separate Process

A status bar polls on the event loop that also draws it, so anything slow it does is
something the desktop stops for. Several of these readings are slow in ways that cannot be
bounded from the caller's side — a D-Bus daemon that is restarting, `pactl` against a
crashed PulseAudio, an HTTP endpoint that accepts a connection and then says nothing.

Moving them here does not make them faster; it makes them somebody else's problem. Each job
runs on its own thread with its own lock, so one that hangs delays only its own stream. The
bar reads the newest entry of a stream, which is an O(1) read against a local socket that
either answers or does not.

## The Job Boundary

A job is a function from the machine's state to a dictionary. It does not know the stream
name it will be published under is a Redis stream, does not choose when it runs, and never
sees a connection. `monitor.py` schedules it and publishes what it returns; `shared/publish.py`
performs the write.

The reason is testability, and the shape of the tests shows it: `jobs.audio.measurement`
takes what `pactl` printed and returns what would be published, so the sink-selection rule
that used to be three interleaved `if`s inside a function that also did I/O is now checked
by nine assertions. The conventions a job follows are in
[../jobs/README.md](../jobs/README.md).

## Failure Is Published, Not Withheld

The consuming side reads the newest entry and renders it. It cannot distinguish *the service
is down*, *the stream is empty* and *the job failed this tick* — all three look like an absent
entry. So a job that could not read what it wanted publishes a conservative reading anyway
and logs why, and the two cases where that would be actively misleading are handled
explicitly rather than by silence:

- `jobs/location.py` returns `None`, publishing nothing, because its payload is a composite:
  a coordinate paired with a stale sunset is a wrong answer, where an ageing entry is at
  worst an old one.
- `jobs/claude_usage.py` re-publishes its last successful reading with `stale: true`, a
  rising `age` and a `reason`, so a consumer can grey out a number it knows is old instead of
  rendering 88 % as 0 %.

Everything else — a closed OBS, a missing `pactl`, a bluetooth daemon that is not up —
publishes the honest empty answer.

## Two Ways In

`monitor.py` is not the only publisher. `helper/pacman_post_transaction.py` writes the
`updates` stream from a pacman `PostTransaction` hook, because the outstanding-updates count
changes at a moment no interval can catch. It imports the stream name and cap from
`jobs/updates.py` rather than restating them, so the hourly job and the hook cannot disagree
about where they are writing.

That is the only exception. Anything else that wants to publish should be a job.

## The Contract With Consumers

Stream names, cadences and payloads are in [notes.md](notes.md), generated from the job
modules themselves. Two properties are worth stating here because a consumer depends on them:

- **The newest entry is the current reading.** Nothing consumes the history; the streams are
  capped and older entries exist only for debugging.
- **A stream name is stable, and renaming one is a two-repository change.** This service and
  its consumers are separate deployments, so they cannot change in the same commit. The
  consuming side is expected to keep reading the old name until every machine runs a backend
  that publishes the new one — see the `broadcast` entry in [issues.md](issues.md) for how
  that was done once.

Connection settings come from `BACKEND_REDIS_HOST` / `BACKEND_REDIS_PORT` / `BACKEND_REDIS_DB`,
and consumers read the same three variables.

## External Dependencies (Conceptual)

- **Redis or Valkey** — without it the service exits at startup rather than collecting
  readings nobody can read.
- **IPinfo** — the geolocation token. Without it `location` publishes nothing and a consumer
  loses sunrise and sunset, which is what drives the desktop's light/dark switch.
- **Claude Code** — its credential file is where `claude_usage` borrows a token. Without it
  that stream reports `available: false`.

Everything else is optional in the sense that its absence is a reading: no OBS, no bluetooth
device, no VPN and no battery are all things the streams can say.
