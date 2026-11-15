# Issues

Open work only. An item is deleted when it is done; the commit that closes it says how, and
`git log -- docs/issues.md` keeps every entry that was ever here.

## Clients (yths.dot-files)

- [ ] Delete the `broadcast` → `stream` fallback in `configuration/qtile/shared/stream.py`
    - (2026-11-15) this service now publishes `broadcast`. The fallback can go once no
      machine runs a backend older than this commit; its comment there dates the rename to
      2026-08-30 and to a `jobs/broadcast.py`, neither of which happened until now.

- [ ] Let `bootstrap.sh` call `./install.sh` instead of repeating its steps
    - (2026-11-15) it copies `backend.service` and the hook files itself, and lists the
      backend packages in its own `setup.toml`. Both copies can drift from this repository:
      its unit copy assumes the clone sits beside the dot files, and its package list is a
      second source of truth beside [setup.toml](../setup.toml) here.

- [ ] `install_credentials` overwrites `~/.config/credentials.json` with only what it asked for
    - (2026-11-15) it collects `IPINFO_TOKEN` and writes a new file, so an `OBS_PASSWORD`
      already there is moved to a `.bak` and stops being read. `./install.sh` here merges
      instead: it asks only for missing keys and keeps the rest.

## Monitor

- [ ] An unreachable Redis logs a traceback per job per tick
    - (2026-11-15) the start-up ping is the only Redis check. If the server goes away later,
      every `publish` raises inside its thread and `run_threaded` logs the full traceback —
      several a second, until Redis returns. One warning when the connection drops and one
      when it recovers would say the same.
- [ ] Refresh `location` when the network changes, not only hourly
    - (2026-11-15) the job runs at start and at every :30. Connecting or dropping the VPN, or
      resuming somewhere else, leaves `location` — and the `vpn` flag recorded with it —
      wrong for up to an hour. The `vpn` job already sees the tunnel change every 10 s.
- [ ] Surface per-job last-success timestamps in a `health` stream so clients can detect a
  stalled job
- [ ] Make the stream cap (`STREAM_MAXLEN`) configurable per stream rather than one global
  constant

## Pacman Hook

- [ ] Parameterize the hardcoded UID range (`1000..59999`) in `_primary_user` for
  distributions that use different conventions
- [ ] `update_count` treats every distribution other than Ubuntu as Arch
    - (2026-11-15) on Fedora or Debian both Arch commands are missing, which now counts as 0
      rather than failing, so `updates` reads 0 there instead of the real count.

## Documentation

- [ ] Add representative screenshots or dashboard examples to `README.md`
- [ ] Document a minimal consumer recipe for clients other than qtile
