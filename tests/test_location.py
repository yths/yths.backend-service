import json
import pathlib
from typing import Any
from unittest.mock import Mock

import pytest

from jobs import location

#: /proc/net/route on a laptop with Wi-Fi and a container bridge; the gateway is 192.168.1.1.
ROUTES = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
wlan0\t00000000\t0101A8C0\t0003\t0\t0\t3005\t00000000\t0\t0\t0
docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
wlan0\t0001A8C0\t00000000\t0001\t0\t0\t3005\t00FFFFFF\t0\t0\t0
"""
HOME = (False, ("wlan0", "0101A8C0"), "2")
TUNNEL = (True, ("wlan0", "0101A8C0"), "2")


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Network:
    """The network as the schedule sees it, for a test to change."""

    def __init__(self) -> None:
        self.state: tuple[Any, ...] = HOME

    def __call__(self) -> tuple[Any, ...]:
        return self.state


@pytest.fixture
def schedule() -> tuple[location.Schedule, Network, Clock]:
    network, clock = Network(), Clock()
    return location.Schedule(network=network, clock=clock), network, clock


# The job keeps what it has seen between ticks; without a fresh one a test inherits the
# lookup of the test before it and never makes its own.
@pytest.fixture(autouse=True)
def fresh_schedule(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(location, "_schedule", location.Schedule(network=lambda: HOME))


def test_the_location_records_whether_it_was_taken_through_the_vpn(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = iter(
        [
            {"loc": "28.0996,-16.6810", "ip": "192.0.2.1", "timezone": "Atlantic/Canary"},
            {"results": {"sunrise": "07:24:14", "sunset": "18:18:08"}},
        ]
    )
    monkeypatch.setattr("jobs.location.requests.get", lambda *_a, **_k: Mock(json=lambda: next(responses)))
    monkeypatch.setattr("jobs.location.vpn.connected", lambda: True)
    r = Mock()
    location.run(r, token="token")
    measurement = json.loads(r.xadd.call_args[0][1]["measurement"])
    assert measurement["timezone"] == "Atlantic/Canary"
    assert measurement["vpn"] is True


# The token was interpolated into the URL, where request and proxy logs record it.
def test_the_token_is_sent_as_a_header_not_in_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    responses = iter(
        [
            {"loc": "1.0,2.0", "ip": "192.0.2.1", "timezone": "UTC"},
            {"results": {"sunrise": "06:00:00", "sunset": "18:00:00"}},
        ]
    )

    def get(url: str, **kwargs: Any) -> Mock:
        calls.append((url, kwargs))
        return Mock(json=lambda: next(responses))

    monkeypatch.setattr("jobs.location.requests.get", get)
    monkeypatch.setattr("jobs.location.vpn.connected", lambda: False)
    location.run(Mock(), token="secret")
    url, kwargs = calls[0]
    assert "secret" not in url
    assert kwargs["headers"] == {"Authorization": "Bearer secret"}


def test_a_failed_lookup_publishes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jobs.location.requests.get", lambda *_a, **_k: Mock(json=dict))
    r = Mock()
    location.run(r, token="token")
    r.xadd.assert_not_called()


def test_the_default_route_is_read_from_the_kernel(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "route"
    path.write_text(ROUTES)
    assert location.default_route(path) == ("wlan0", "0101A8C0")


# With a cable plugged in beside Wi-Fi there are two default routes, and traffic takes one.
def test_the_default_route_is_the_one_with_the_lowest_metric(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "route"
    path.write_text(ROUTES + "enp0s31f6\t00000000\t010AA8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n")
    assert location.default_route(path) == ("enp0s31f6", "010AA8C0")


def test_no_default_route_is_no_route(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "route"
    path.write_text(ROUTES.splitlines()[0] + "\n")
    assert location.default_route(path) is None
    assert location.default_route(tmp_path / "missing") is None


def test_the_first_tick_looks_up(schedule: tuple[location.Schedule, Network, Clock]) -> None:
    assert schedule[0].due()


def test_an_unchanged_network_is_looked_up_once_an_hour(schedule: tuple[location.Schedule, Network, Clock]) -> None:
    plan, _network, clock = schedule
    assert plan.due()
    plan.done(found=True)
    clock.now += 3599
    assert not plan.due()
    clock.now += 1
    assert plan.due()


# The position, and the vpn flag recorded with it, stayed wrong for up to an hour after
# the tunnel came up or the machine woke on another network.
def test_a_changed_network_is_looked_up_again(schedule: tuple[location.Schedule, Network, Clock]) -> None:
    plan, network, clock = schedule
    assert plan.due()
    plan.done(found=True)

    network.state = TUNNEL
    clock.now += 10
    # The tick that sees the change waits: the tunnel is up before traffic takes it.
    assert not plan.due()
    clock.now += 10
    assert plan.due()
    plan.done(found=True)
    clock.now += 10
    assert not plan.due()


def test_a_network_that_keeps_changing_is_waited_out(schedule: tuple[location.Schedule, Network, Clock]) -> None:
    plan, network, _clock = schedule
    assert plan.due()
    plan.done(found=True)
    for carrier in ("3", "4", "5"):
        network.state = (False, ("wlan0", "0101A8C0"), carrier)
        assert not plan.due()
    assert plan.due()


# A failed lookup used to wait for the next full hour, with the old position standing.
def test_a_failed_lookup_is_retried_sooner_and_then_less_often(
    schedule: tuple[location.Schedule, Network, Clock],
) -> None:
    plan, _network, clock = schedule
    waits = []
    for _ in range(9):
        assert plan.due()
        plan.done(found=False)
        waits.append(plan.next_lookup - clock.now)
        clock.now = plan.next_lookup
    assert waits == [30, 60, 120, 240, 480, 960, 1920, 3600, 3600]


def test_a_change_of_network_ends_the_wait_after_a_failure(schedule: tuple[location.Schedule, Network, Clock]) -> None:
    plan, network, clock = schedule
    for _ in range(5):
        assert plan.due()
        plan.done(found=False)
        clock.now = plan.next_lookup
    assert plan.due()
    plan.done(found=False)
    assert plan.next_lookup - clock.now == 960

    network.state = TUNNEL
    assert not plan.due()
    assert plan.due()
    plan.done(found=False)
    assert plan.next_lookup - clock.now == 30


def test_the_job_asks_nothing_between_lookups(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = iter(
        [
            {"loc": "1.0,2.0", "ip": "192.0.2.1", "timezone": "UTC"},
            {"results": {"sunrise": "06:00:00", "sunset": "18:00:00"}},
        ]
    )
    get = Mock(side_effect=lambda *_a, **_k: Mock(json=lambda: next(responses)))
    monkeypatch.setattr("jobs.location.requests.get", get)
    monkeypatch.setattr("jobs.location.vpn.connected", lambda: False)
    r = Mock()
    for _ in range(3):
        location.run(r, token="token")
    assert get.call_count == 2
    r.xadd.assert_called_once()


# The retries after a failure come every few minutes; each used to be a warning.
def test_an_outage_is_logged_once(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    clock = Clock()
    monkeypatch.setattr(location, "_schedule", location.Schedule(network=lambda: HOME, clock=clock))
    monkeypatch.setattr("jobs.location.requests.get", lambda *_a, **_k: Mock(json=dict))
    with caplog.at_level("INFO", logger="jobs.location"):
        for _ in range(3):
            location.run(Mock(), token="token")
            clock.now += 3600
    assert [record.levelname for record in caplog.records] == ["WARNING"]
