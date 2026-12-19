import json
from unittest.mock import Mock

import pytest

from jobs import health


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


def test_a_job_that_succeeded_says_when(clock: Clock) -> None:
    registry = health.Registry(clock=clock)
    registry.expect("vpn", 10)
    clock.now += 60
    registry.succeeded("vpn")
    clock.now += 7
    assert registry.build_measurement() == {
        "jobs": {"vpn": {"interval": 10, "last_success": "2027-01-15T08:01:00+00:00", "age": 7}}
    }


# A job that raises on every tick from the start has no last success to grow old. Its age
# counts from the start of the service, so the one comparison with the interval finds it.
def test_a_job_that_never_succeeded_ages_from_the_start_of_the_service(clock: Clock) -> None:
    registry = health.Registry(clock=clock)
    registry.expect("location", 10)
    clock.now += 300
    assert registry.build_measurement()["jobs"]["location"] == {"interval": 10, "last_success": None, "age": 300}


# A job that is not scheduled -- bluetooth without a system D-Bus -- is not a stalled job.
def test_only_scheduled_jobs_are_listed(clock: Clock) -> None:
    registry = health.Registry(clock=clock)
    registry.expect("audio", 1)
    registry.succeeded("bluetooth")
    assert list(registry.build_measurement()["jobs"]) == ["audio"]


def test_the_job_publishes_to_the_health_stream(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> None:
    registry = health.Registry(clock=clock)
    registry.expect("audio", 1)
    monkeypatch.setattr(health, "registry", registry)
    r = Mock()
    health.run(r)
    stream, fields = r.xadd.call_args.args
    assert stream == "health"
    assert json.loads(fields["measurement"]) == registry.build_measurement()
