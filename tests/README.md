# Tests

The logic of each job — parsing `pactl`, `nordvpn status`, `tlp-stat` and the sysfs battery
files, building the Claude usage and portfolio payloads, choosing what to publish when a
command fails — checked without Redis, D-Bus, a sound card or a network. Redis is a `Mock`,
subprocesses and HTTP calls are monkeypatched, and filesystem fixtures live in `tmp_path`.

```bash
pytest                         # from the repository root
pytest tests/test_audio.py -v
```

`hooks/pre-commit` runs them alongside `ruff`, so a commit that breaks one is refused.

## What Is Covered

One file per module under test, named for it: `test_<stream>.py` for `jobs/<stream>.py`,
and `test_backfill_portfolio.py` for the script that rewrites a stream, against a pipeline
that records what it is told.
Most tests guard a defect that actually occurred — a token in a URL, a socket leaked once a
second, a missing `yay` zeroing the update count — and the comment above each names the
failure it prevents, because a test whose purpose is not obvious gets deleted the first time
it is inconvenient.

## What Is Not

The scheduler loop, the systemd unit, the pacman hook as root, and anything against a live
Redis. Those are checked by running the service: `docs/tips.md` has the recipe for running
one job against a scratch database.
