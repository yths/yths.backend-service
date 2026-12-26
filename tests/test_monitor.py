import json
import threading
from unittest.mock import patch

import schedule

import monitor
from helper import list_streams


class _FakeRedis:
    def __init__(self):
        self.calls = []

    def xadd(self, stream, fields, maxlen=None, approximate=None):
        self.calls.append((stream, json.loads(fields["measurement"]), maxlen))


class _Job:
    """The whole job contract, as a stand-in for a module."""

    STREAM = "test"
    MAXLEN = 10
    PAYLOAD = "`x: int`"

    def __init__(self, measurement=None, raises=None):
        self.measurement = measurement
        self.raises = raises
        self.__name__ = "jobs.test"

    def cadence(self, scheduler):
        return scheduler.every().second

    def collect(self, credentials):
        if self.raises is not None:
            raise self.raises
        return self.measurement


def test_every_job_declares_the_whole_contract():
    # A job missing STREAM or MAXLEN takes the scheduler down at startup, and one missing
    # PAYLOAD publishes a stream no document describes.
    assert list_streams.incomplete_jobs() == []


def test_no_two_jobs_write_the_same_stream():
    # Two jobs on one stream interleave silently: readers see both payloads alternating and
    # neither job is wrong on its own.
    names = [job.STREAM for job in monitor.JOBS]
    assert len(names) == len(set(names))


def test_run_job_publishes_what_collect_returned():
    r = _FakeRedis()
    monitor.run_job(_Job({"x": 1}), r, {})
    assert r.calls == [("test", {"x": 1}, 10)]


def test_a_job_returning_none_publishes_nothing():
    # location's contract: a composite payload half-filled is worse than the ageing entry the
    # consumer already has.
    r = _FakeRedis()
    monitor.run_job(_Job(None), r, {})
    assert r.calls == []


def test_a_raising_job_does_not_take_the_thread_down():
    # One job may fail in ways it did not anticipate; the other seven streams must keep being
    # written, so the failure is logged and contained.
    monitor._locks.clear()
    monitor.run_threaded(_Job(raises=RuntimeError("boom")), _FakeRedis(), {})
    for thread in threading.enumerate():
        if thread.name == "test":
            thread.join(timeout=5)
    assert not monitor._locks["test"].locked()


def test_an_overrunning_job_drops_its_next_tick():
    # A stream of current readings has nothing to gain from a queued late tick, and a job
    # that piles up threads eventually starves the ones that are keeping up.
    monitor._locks.clear()
    job = _Job({"x": 1})
    monitor._locks[job.STREAM] = threading.Lock()
    monitor._locks[job.STREAM].acquire()
    r = _FakeRedis()
    monitor.run_threaded(job, r, {})
    assert r.calls == []


def test_schedule_jobs_registers_every_job_at_its_own_cadence():
    scheduler = schedule.Scheduler()
    monitor.schedule_jobs(scheduler, _FakeRedis(), {})
    assert len(scheduler.jobs) == len(monitor.JOBS)


def test_missing_credentials_are_not_an_error():
    # A host with no credentials file still publishes six of the eight streams; the two that
    # need a token report their own absence of one.
    assert monitor.read_credentials("/nonexistent/credentials.json") == {}


def test_malformed_credentials_are_not_an_error():
    with patch("builtins.open", side_effect=ValueError):
        assert monitor.read_credentials("/whatever") == {}
