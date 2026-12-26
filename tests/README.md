# Tests

The pure logic: functions that take values and return values, with no Redis, no D-Bus, no
`pactl` and no network. That is most of what this repository gets wrong, and all of what can
be checked on a machine that is not running the service.

```bash
pytest                          # from the repository root
pytest tests/test_audio.py -v
```

`helper/hooks/pre-commit` runs them alongside `ruff` and `gendocs.py`, so a commit that
breaks one is refused.

## What Is Covered

One file per module under test, named for it. Every test guards a defect that actually
occurred or a contract a consumer depends on — the OBS authentication error that escaped the
job and published nothing, the composite payload that must skip rather than half-publish,
the volume that arrives from `pactl` as the string `"46%"`. The comment above each names the
failure it prevents, because a test whose purpose is not obvious gets deleted the first time
it is inconvenient.

Two of them are structural rather than behavioural: `tests/test_monitor.py` asserts that
every job declares the whole contract and that no two jobs write the same stream. Those are
also checked by `helper/gendocs.py`, deliberately — the generator refuses to write documentation
around a broken layout, and the test says the same thing where a contributor is already looking.

## What Is Not

Anything needing the machine the service runs on: a live Redis, a connected bluetooth device,
an OBS instance, a VPN. The jobs are shaped so that the part which can be tested is a
function of values — `jobs.audio.measurement` takes what `pactl` said and returns what would
be published — and the part that cannot is the two lines that call `pactl`.
