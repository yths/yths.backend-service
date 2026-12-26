# Shared Modules

Code used by more than one job, or by a job and a tool. These are not jobs: nothing here
publishes a stream, and `monitor.py` never schedules them.

`shared` is importable as `import shared.publish` because `monitor.py` runs from the
repository root, and the tools under `helper/` put that root on `sys.path` themselves.
Neither directory needs an `__init__.py`.

## Modules

- **`publish.py`** — the Redis connection and the one write every job performs:
  `publish(r, stream, measurement, maxlen)` appends a single JSON `measurement` field to a
  capped stream. Owning both the connection settings and the write here is what lets a
  stream be renamed, or a cap changed, in one place — the four `BACKEND_REDIS_*` variables
  used to be transcribed separately into the service, the pacman hook and the debug tool.
- **`subprocess_safe.py`** — `run(argv, timeout)` with a wall-time bound the standard
  library does not give. `subprocess.run(timeout=N)` kills the child after N seconds and
  then waits indefinitely for it to be reaped, which pins the calling thread forever if the
  child is in uninterruptible sleep. This kills the whole process group and gives up after a
  bounded second wait.
- **`update_count.py`** — `count_outstanding_updates()` for Arch and Ubuntu. Shared because
  `jobs/updates.py` runs it hourly and `helper/pacman_post_transaction.py` runs it the moment
  a transaction ends; two copies would answer differently on the same machine.

## What Belongs Here

Code that two or more jobs need, or that a job shares with a tool outside the service. A
module used by exactly one job belongs in that job.

Nothing here may import `schedule` or reach into `jobs`: this directory is what the jobs are
built from, so a dependency in that direction is a cycle waiting to be written.
