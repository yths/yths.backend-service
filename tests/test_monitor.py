import json
import pathlib
import pkgutil
from collections.abc import Callable
from unittest.mock import Mock

import pytest
import schedule

import jobs
import monitor
from jobs import health, power_supply, updates, vpn


def test_absent_credentials_disable_rather_than_stop_the_service(tmp_path: pathlib.Path) -> None:
    assert monitor.read_credentials(tmp_path / "missing.json") == {}


# A half-edited credentials file used to crash the service at start, in a restart loop.
def test_malformed_credentials_are_reported_and_ignored(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "credentials.json"
    path.write_text("{ not json")
    assert monitor.read_credentials(path) == {}


def test_credentials_are_read(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps({"IPINFO_TOKEN": "token"}))
    assert monitor.read_credentials(path) == {"IPINFO_TOKEN": "token"}


def finish(job: Callable[..., None]) -> None:
    """Wait for the thread ``run_threaded`` started for ``job``: it holds the job's lock."""
    lock = monitor._job_locks[job]
    assert lock.acquire(timeout=5)
    lock.release()


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> health.Registry:
    fresh = health.Registry()
    monkeypatch.setattr(health, "registry", fresh)
    return fresh


def test_a_job_that_returns_is_a_success(registry: health.Registry) -> None:
    def run() -> None:
        pass

    monitor.run_threaded(run)
    finish(run)
    assert monitor.job_name(run) in registry.successes


# A job raising on every tick is the stall the health stream exists to show.
def test_a_job_that_raises_is_not_a_success(registry: health.Registry, caplog: pytest.LogCaptureFixture) -> None:
    def run() -> None:
        raise RuntimeError("no")

    monitor.run_threaded(run)
    finish(run)
    assert registry.successes == {}
    assert "raised" in caplog.text


def test_a_job_is_named_after_its_stream() -> None:
    assert monitor.job_name(vpn.run) == "vpn"
    assert monitor.job_name(power_supply.run) == "power_supply"
    # The one module with a second job: it must not report as the first.
    assert monitor.job_name(power_supply.refresh_tlp) == "power_supply.refresh_tlp"


def test_scheduling_a_job_tells_health_how_often_to_expect_it(registry: health.Registry) -> None:
    scheduler = schedule.Scheduler()
    monitor.every(scheduler.every(10).seconds, vpn.run, r=None)
    monitor.every(scheduler.every().hour, updates.run, r=None)
    monitor.every(scheduler.every().minute, power_supply.refresh_tlp)
    assert registry.intervals == {"vpn": 10, "updates": 3600, "power_supply.refresh_tlp": 60}
    assert len(scheduler.jobs) == 3


# Every stream a client reads has to be in health, or a stall of its job goes unseen.
def test_every_scheduled_job_is_registered(registry: health.Registry, monkeypatch: pytest.MonkeyPatch) -> None:
    scheduler = schedule.Scheduler()
    monkeypatch.setattr(monitor, "schedule", scheduler)
    monkeypatch.setattr("monitor.bluetooth.connect", lambda: None)
    monitor.schedule_jobs(Mock(), {})
    streams = {module.name for module in pkgutil.iter_modules(jobs.__path__)}
    assert streams <= set(registry.intervals)
    assert len(scheduler.jobs) == len(registry.intervals)
