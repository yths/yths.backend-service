"""Run the collection jobs on their own cadences and publish what they return.

This file is the scheduler and nothing else. What each stream contains, how often it is
written and how a failure degrades are decisions that belong to the job that owns the
stream, and live one per file under `jobs/`; adding a stream here is one import and one row
in `JOBS`.
"""

import json
import logging
import os
import sys
import threading
import time
import types

import redis.exceptions
import schedule

import jobs.audio
import jobs.bluetooth
import jobs.broadcast
import jobs.claude_usage
import jobs.location
import jobs.power_supply
import jobs.updates
import jobs.vpn
import shared.publish

#: Every collection job. Order is not load-bearing: each writes its own stream and no job
#: reads another's, so they are listed alphabetically.
JOBS: tuple[types.ModuleType, ...] = (
    jobs.audio,
    jobs.bluetooth,
    jobs.broadcast,
    jobs.claude_usage,
    jobs.location,
    jobs.power_supply,
    jobs.updates,
    jobs.vpn,
)

CREDENTIALS_PATH = os.path.expanduser("~/.config/credentials.json")

logger = logging.getLogger("backend")

#: One lock per job, so a job that overruns skips its next tick instead of overlapping with
#: itself. Created on first use rather than declared, so a new job needs no entry here.
_locks: dict[str, threading.Lock] = {}


def read_credentials(path: str = CREDENTIALS_PATH) -> dict[str, str]:
    """The API tokens and passwords the jobs need, or an empty mapping.

    A missing or malformed file is not an error: the jobs that need a credential report
    their own absence of one, and the rest have nothing to read here.
    """
    try:
        with open(path) as input_handle:
            credentials = json.load(input_handle)
    except (OSError, ValueError):
        logger.info("no credentials at %s; jobs that need one will say so", path)
        return {}
    return credentials if isinstance(credentials, dict) else {}


def run_job(job: types.ModuleType, r: redis.Redis, credentials: dict[str, str]) -> None:
    """Collect one measurement and publish it. A job returning ``None`` publishes nothing."""
    measurement = job.collect(credentials)
    if measurement is not None:
        shared.publish.publish(r, job.STREAM, measurement, maxlen=job.MAXLEN)


def run_threaded(job: types.ModuleType, r: redis.Redis, credentials: dict[str, str]) -> None:
    """Dispatch ``job`` on a daemon thread, dropping the tick if it is still running.

    Every job talks to something that can stall -- a DBus daemon, a subprocess, an HTTP
    endpoint -- so running them on the scheduler's own thread would let the slowest one set
    the cadence of all the others. Dropping rather than queueing is the right choice for a
    stream of current readings: a tick that is already late has nothing left to say.
    """
    lock = _locks.setdefault(job.STREAM, threading.Lock())
    if not lock.acquire(blocking=False):
        logger.info("%s: skipping this tick, the previous one is still running", job.STREAM)
        return

    def target() -> None:
        try:
            run_job(job, r, credentials)
        except Exception:
            # A job may fail in ways it did not anticipate; what must not happen is that it
            # takes the scheduler thread, or the other seven streams, down with it. The
            # traceback is logged in full rather than swallowed.
            logger.exception("%s: job raised", job.STREAM)
        finally:
            lock.release()

    threading.Thread(target=target, daemon=True, name=job.STREAM).start()


def schedule_jobs(
    scheduler: schedule.Scheduler, r: redis.Redis, credentials: dict[str, str]
) -> schedule.Scheduler:
    """Register every job with ``scheduler`` at the cadence the job itself declares."""
    for job in JOBS:
        job.cadence(scheduler).do(run_threaded, job=job, r=r, credentials=credentials)
    return scheduler


def serve(scheduler: schedule.Scheduler) -> int:
    """Run the scheduler until interrupted.

    Every job runs once at startup rather than at its first due time, so a consumer that
    starts with the service does not spend an hour with an empty `updates` stream.
    """
    scheduler.run_all()
    try:
        while True:
            try:
                scheduler.run_pending()
            except Exception:
                # Same reasoning as in run_threaded, one level up: the loop is the service.
                logger.exception("scheduler tick failed")
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("shutting down")
    return 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # The OBS client logs a stack trace at every failed connection attempt, which is the
    # normal state of affairs while OBS is closed.
    logging.getLogger("obsws_python").setLevel(logging.CRITICAL)

    r = shared.publish.connect()
    try:
        r.ping()
    except redis.exceptions.ConnectionError:
        logger.error(
            "redis is unreachable at %s:%s; nothing can be published",
            shared.publish.HOST,
            shared.publish.PORT,
        )
        return 1

    return serve(schedule_jobs(schedule.default_scheduler, r, read_credentials()))


if __name__ == "__main__":
    sys.exit(main())
