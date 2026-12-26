# Issues

## Structure

- [x] Rename the `stream` Redis stream to `broadcast`
    - (2026-08-30) raised on the consuming side, where `stream` had to mean two things in one
      line: `read_measurement(self.r, "stream")` named both the transport and one particular
      subject of it. Every other stream's name is its subject, and this one could not be.
    - (2026-08-30) done here as a plain rename rather than a dual publish: the consuming side
      already falls back to the old name when the new one is empty, so a machine running an
      older backend keeps working and one running this backend is read correctly. The
      fallback entry in the consumer can be deleted once every machine runs this version.
    - (2026-08-30) the old `stream` key is not deleted by the rename — nothing removes a key
      a job stops writing. `redis-cli -n 1 DEL stream` clears it once the new one is
      publishing.
- [x] Make the stream cap configurable per stream rather than a single global constant
    - (2026-08-30) each job declares its own `MAXLEN`, defaulting to
      `shared.publish.DEFAULT_MAXLEN`. `claude_usage` was already the counter-example that
      made this concrete, and it now says so in the module rather than in `monitor.py`.
    - (2026-08-30) the cap appears in the generated stream table, so a stream that keeps an
      unusual amount of history says so where a reader is already looking.
- [x] Split `monitor.py` into one module per stream
    - (2026-08-30) the file was eight `job_*` functions plus a `__main__` block holding the
      Redis connection, the D-Bus proxy, the credential load and every schedule registration.
      Nothing under that block can be imported, so nothing could check that the service
      schedules what it claims without running it.
    - (2026-08-30) a job now declares `STREAM`, `MAXLEN`, `PAYLOAD`, `cadence()` and
      `collect()`, and `monitor.py` is a scheduler that knows none of them. The measurable
      consequence: the sink-selection rule in `audio` went from untestable to nine assertions,
      because it no longer shares a function with the subprocess call that feeds it.
- [x] Generate the stream schema table rather than maintaining it
    - (2026-08-30) it named `stream` for exactly as long as it was hand-written. Name, cadence
      and cap are now read off the job module; the payload description is a `PAYLOAD` constant
      beside the code that builds the dictionary. `helper/gendocs.py --check` fails on a stale
      block, and the pre-commit hook runs it.

## Monitor

- [ ] Surface per-job last-success timestamps in a `health` stream so consumers can detect a
      stalled job
    - `claude_usage` solves this for itself with `stale` / `age`; generalizing that shape is
      the open work. The job contract is now uniform enough for `monitor.py` to record it
      centrally, which it was not before.
- [ ] `jobs/audio.py` spawns two subprocesses a second
    - down from four: `pactl --format=json list sinks` already carries the mute flag and the
      volume of every sink, so three calls collapsed into one. The remaining two are
      `list sinks` and `get-default-sink`. Subscribing to PulseAudio events instead of polling
      would remove both, at the cost of a dependency on a client library
- [ ] `claude_usage` depends on an internal, undocumented endpoint (`/api/oauth/usage`) and on
      the layout of Claude Code's credential file — both can change without notice. Failure is
      non-fatal (the stream flags itself `stale` with a `reason`), but a schema change would
      need `jobs/claude_usage.py` revisited

## Pacman Hook

- [ ] Parameterize the hardcoded UID range (`1000..59999`) in `_primary_user` for non-Arch
      distributions that use different conventions

## Documentation

- [ ] Document a minimal consumer recipe for clients other than the qtile bar
    - `XREVRANGE <stream> + - COUNT 1`, decode the `measurement` field, handle an empty
      result. [tips.md](tips.md) shows the command; what is missing is the failure-handling
      half, which is the part a consumer gets wrong
- [ ] Add a screenshot or sample payload dump to `README.md`

## Bugs

- [x] The bluetooth D-Bus proxy was built once, at startup
    - (2026-08-30) BlueZ is a system service this one does not control: it can be slow to
      appear at boot and can be restarted underneath a running service. A failure at startup
      took the whole service down, and a restart afterwards left the stream permanently empty
      with no way back short of restarting the unit. The proxy is now built on first use and
      rebuilt after a failure.
- [x] `GLib` was caught without being imported
    - (2026-08-30) `jobs/bluetooth.py` caught `gi.repository.GLib.Error` while importing only
      `gi.repository.Gio`. It worked because Gio pulls GLib in, which is to say it worked by
      accident and would have raised `AttributeError` inside an exception handler the day that
      changed.
- [x] `claude_usage` spent three of every four requests being rate limited
    - (2026-08-30) 9 276 `429`s between 2026-08-09 and today, one every 30 s. Measured from
      the stream rather than guessed: 61 of 240 consecutive polls carried data, and the gaps
      between them were 120 s apart. The endpoint serves one request every two minutes and
      refuses the rest, so the 30 s cadence bought no freshness — it only produced three
      rejections per reading and a WARNING line for each.
    - (2026-08-30) the cadence is 120 s, and a `429` now arms a backoff during which the job
      publishes its cached reading and makes no request. `Retry-After` is honoured only when
      positive: this endpoint sends `Retry-After: 0` with its rejection, and obeying that
      literally is what a client must not do.
    - (2026-08-30) the visible half of the same bug: `STALE_AFTER` was `INTERVAL * 2` = 60 s
      against an endpoint refreshing every 120, so a current reading was flagged `stale` for
      half of every cycle. It stays derived from the cadence, which now makes it 240 s.
    - (2026-08-30) `MAXLEN` is derived too. At 2880 entries it was ~24 h at 30 s and would
      have become four days at 120 s; `DEFAULT_MAXLEN // INTERVAL` keeps it a day whatever
      the cadence is.
- [x] The unit's restart rate limit was in the wrong section
    - (2026-08-30) `StartLimitIntervalSec` and `StartLimitBurst` belong to `[Unit]`, not
      `[Service]`; systemd logged "Unknown key" and ignored both, so `Restart=on-failure`
      had no limit at all. A service that fails at startup — an unreachable Redis, say —
      restarted every eight seconds indefinitely. `systemd-analyze --user verify` names it.
- [x] Subprocess calls could hang the scheduler
    - (2026-05-16) replaced ad-hoc invocations with the `shared/subprocess_safe.py` wrapper
- [x] OBS auth failure leaked exceptions to the scheduler
    - (2026-05-16) made the OBS connection lazy and per-tick recoverable
    - (2026-08-30) correction: only half of it was. Making the connection lazy fixed the
      *closed OBS* case, which raises `ConnectionRefusedError`. A rejected password raises
      `obsws_python.error.OBSSDKError`, which is not a socket error and was never in the
      caught set — so it still escaped into the scheduler's blanket handler, which logged it
      and published nothing. An absent entry is exactly what a consumer renders as *the
      service is dead*, so a wrong password looked identical to a dead backend.
    - (2026-08-30) now caught alongside the connection errors and published as `obs: false`.
      `tests/test_broadcast.py` asserts it, because the reason it survived one fix is that
      nothing exercised the authenticated path.
