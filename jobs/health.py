"""Whether every job is still running: when each last finished without raising.

The age of a stream's newest entry says how old a measurement is, not why. ``location`` and
``portfolio`` publish nothing while they have nothing new to say, and an hourly stream is an
hour old when all is well, so a job that hangs or raises on every tick looks, for a long
time, like one with nothing to report. This stream tells the two apart.

A success is ``run`` returning. It is not a new measurement: a job that looked and found
nothing to publish has succeeded, and how old its measurement is stays the business of its
own stream. ``monitor.py`` reports each success and each job's interval as it schedules it.
"""

import datetime
import threading
import time
from typing import Any

import redis

from jobs import publish


class Registry:
    """What is known about the jobs: how often each is due, and when it last succeeded."""

    def __init__(self, clock: Any = time.time) -> None:
        self.clock = clock
        self.started = clock()
        self.intervals: dict[str, float] = {}
        self.successes: dict[str, float] = {}
        self.lock = threading.Lock()

    def expect(self, job: str, interval: float) -> None:
        """``job`` is scheduled every ``interval`` seconds."""
        with self.lock:
            self.intervals[job] = interval

    def succeeded(self, job: str) -> None:
        with self.lock:
            self.successes[job] = self.clock()

    def build_measurement(self) -> dict[str, Any]:
        """The ``health`` payload: every scheduled job, succeeded yet or not."""
        now = self.clock()
        with self.lock:
            intervals, successes = dict(self.intervals), dict(self.successes)
        jobs = {}
        for job, interval in sorted(intervals.items()):
            last = successes.get(job)
            jobs[job] = {
                "interval": int(interval),
                "last_success": None
                if last is None
                else datetime.datetime.fromtimestamp(last, datetime.UTC).isoformat(timespec="seconds"),
                # Counted from the start of the service until there is a success, so that one
                # comparison with ``interval`` finds a job that never ran as well as one that
                # stopped.
                "age": int(now - (self.started if last is None else last)),
            }
        return {"jobs": jobs}


registry = Registry()


def run(r: redis.Redis) -> None:
    publish(r, "health", registry.build_measurement())
