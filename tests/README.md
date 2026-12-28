# Tests

The logic of each job — parsing `pactl`, `nordvpn status`, `tlp-stat` and the sysfs battery
files, building the Claude usage and portfolio payloads, choosing what to publish when a
command fails — checked without Redis, D-Bus, a sound card or a network. Redis is a `Mock`,
subprocesses and HTTP calls are monkeypatched, and filesystem fixtures live in `tmp_path`.

```bash
just test                        # every test
just green tests/test_audio.py   # one file, or one test with ::<name>
```

`just check` runs them with the other gates, and `hooks/pre-commit` runs that, so a commit
that breaks one is refused. `conftest.py` stands in for PyGObject where it is not installed.

## What Is Covered

One file per module under test, named for it: `test_<stream>.py` for `jobs/<stream>.py`,
and the same for the scripts at the root. `test_stream_rebuild.py` checks the rewriting of
a stream against a pipeline that records what it is told, and `test_withings.py` checks the
job against a stand-in for the API that answers what a test tells it to.
Most tests guard a defect that actually occurred — a token in a URL, a socket leaked once a
second, a missing `yay` zeroing the update count — and the comment above each names the
failure it prevents, because a test whose purpose is not obvious gets deleted the first time
it is inconvenient.

## What Is Not

The scheduler loop, the systemd unit, the pacman hook as root, and anything against a live
Redis. Those are checked by running the service: `docs/tips.md` has the recipe for running
one job against a scratch database.
