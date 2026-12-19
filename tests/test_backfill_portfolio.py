import json
from typing import Any

import pytest
import redis.exceptions

import backfill_portfolio
from backfill_portfolio import Entry


def chart(*points: dict[str, Any]) -> dict[str, Any]:
    """A successful envelope, in the shape sc 1.4.0 builds it for ``broker chart``."""
    return {
        "ok": True,
        "command": "broker.chart",
        "data": {
            "account_id": "account-1",
            "portfolio_id": "portfolio-1",
            "result": {
                "data_points": list(points),
                "point_count": len(points),
                "target": "portfolio",
                "timeframe": "max",
            },
        },
    }


def point(timestamp: str, valuation: Any = 1000.0, absolute_return: Any = 50.0) -> dict[str, Any]:
    return {"timestamp_utc": timestamp, "valuation": valuation, "absolute_return": absolute_return}


def written_by_the_service(entry_id: bytes, total: float = 1234.56) -> Entry:
    return entry_id, {b"measurement": json.dumps({"available": True, "total": total}).encode()}


def backfilled(entry_id: bytes) -> Entry:
    payload = {"available": True, "total": 1.0, "backfilled": True}
    return entry_id, {b"measurement": json.dumps(payload).encode()}


#: 2026-04-18T21:00:00Z and the day after, as entry ids count time.
FIRST, SECOND = 1776546000000, 1776632400000


def test_a_day_becomes_the_stream_s_payload_at_the_time_the_broker_valued_it() -> None:
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z", 1000.5, 50.25)))
    assert days == {
        FIRST: {
            "available": True,
            "total": 1000.5,
            "securities": None,
            "crypto": None,
            "valued_at": "2026-04-18T21:00:00Z",
            "returns": {"max": 50.25},
            "backfilled": True,
        }
    }


# A client tells an answer given on the day from the broker's later account of it by this
# key alone; without it the stream's "every entry is one fresh answer" would be untrue.
def test_every_day_put_in_says_that_it_was() -> None:
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z"), point("2026-04-19T21:00:00Z")))
    assert [payload["backfilled"] for payload in days.values()] == [True, True]


# A point that cannot be placed in time or has no value would be a day at nothing, or an
# entry id Redis refuses, which fails the whole transaction.
@pytest.mark.parametrize(
    "bad",
    [
        point("not a time"),
        point("2026-04-18T21:00:00"),
        point(None),  # type: ignore[arg-type]
        point("2026-04-18T21:00:00Z", valuation=None),
        point("2026-04-18T21:00:00Z", valuation="n/a"),
        point("2026-04-18T21:00:00Z", valuation=True),
        point("2026-04-18T21:00:00Z", valuation=float("nan")),
        "not a point",
    ],
)
def test_a_point_without_a_time_or_a_value_is_left_out(bad: Any) -> None:
    days = backfill_portfolio.history(chart(bad, point("2026-04-19T21:00:00Z")))
    assert list(days) == [SECOND]


# sc passes a chart's amounts on as numbers or as decimal strings, whichever the broker
# sent. With strings refused, a broker that sends them would have no history at all.
def test_a_decimal_string_is_read_as_the_amount_it_is() -> None:
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z", "1000.50", "-12.25")))
    assert days[FIRST]["total"] == 1000.5
    assert days[FIRST]["returns"] == {"max": -12.25}


def test_a_day_whose_return_is_not_a_number_keeps_its_value() -> None:
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z", absolute_return=None)))
    assert days[FIRST]["total"] == 1000.0
    assert days[FIRST]["returns"] == {"max": None}


@pytest.mark.parametrize(
    "envelope",
    [
        None,
        "sc: command not found",
        {"ok": False, "error": {"code": "no_session"}},
        {"ok": True, "data": {"result": {"data_points": "none"}}},
        {"ok": True, "data": None},
    ],
)
def test_an_answer_that_is_not_a_chart_gives_no_days(envelope: Any) -> None:
    assert backfill_portfolio.history(envelope) == {}


# The whole point: older entries first, and what the service wrote exactly as it wrote it.
def test_the_past_goes_before_what_the_service_wrote_and_that_is_untouched() -> None:
    recorded = [written_by_the_service(b"1797664448136-0"), written_by_the_service(b"1797664748140-0")]
    days = backfill_portfolio.history(chart(point("2026-04-19T21:00:00Z"), point("2026-04-18T21:00:00Z")))

    entries = backfill_portfolio.rebuilt(recorded, days)

    assert [entry_id for entry_id, _fields in entries] == [
        b"1776546000000-0",
        b"1776632400000-0",
        b"1797664448136-0",
        b"1797664748140-0",
    ]
    assert entries[2:] == recorded


# From its first entry on, the stream holds what the broker answered at the time. A later
# account of the same days, laid between those entries, would be a second, different record.
def test_a_day_the_service_already_recorded_is_not_put_in() -> None:
    recorded = [written_by_the_service(f"{FIRST - 1}-0".encode())]
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z"), point("2026-04-19T21:00:00Z")))

    assert backfill_portfolio.rebuilt(recorded, days) == recorded


# Run a second time, the first run's entries were kept as if the service had written them,
# and the stream got every past day twice.
def test_running_it_again_replaces_what_it_put_in_before() -> None:
    existing = [backfilled(f"{FIRST}-0".encode()), written_by_the_service(b"1797664448136-0")]
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z", 2000.0)))

    entries = backfill_portfolio.rebuilt(existing, days)

    assert len(entries) == 2
    assert json.loads(entries[0][1][b"measurement"])["total"] == 2000.0
    assert entries[1] == existing[1]


def test_removing_leaves_only_what_the_service_wrote() -> None:
    existing = [backfilled(f"{FIRST}-0".encode()), written_by_the_service(b"1797664448136-0")]
    assert backfill_portfolio.rebuilt(existing, {}) == existing[1:]


def test_a_stream_with_nothing_in_it_takes_the_whole_history() -> None:
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z"), point("2026-04-19T21:00:00Z")))
    assert len(backfill_portfolio.rebuilt([], days)) == 2


# An entry that is not a measurement is the service's as far as this script can tell, and
# must come back out of the rebuild as it went in.
@pytest.mark.parametrize("fields", [{}, {b"measurement": b"{not json"}, {b"measurement": b"[1, 2]"}])
def test_an_entry_that_cannot_be_read_is_kept_as_the_service_s(fields: dict[bytes, bytes]) -> None:
    assert not backfill_portfolio.is_backfilled(fields)
    assert backfill_portfolio.rebuilt([(b"5-0", fields)], {}) == [(b"5-0", fields)]


class Pipe:
    """A watching pipeline: reads answer at once, writes are collected after ``multi``."""

    def __init__(self, existing: list[Entry]) -> None:
        self.existing = existing
        self.commands: list[tuple[Any, ...]] = []

    def xrange(self, stream: str) -> list[Entry]:
        return self.existing

    def multi(self) -> None:
        self.commands.append(("multi",))

    def delete(self, stream: str) -> None:
        self.commands.append(("delete", stream))

    def xadd(self, stream: str, fields: dict[bytes, bytes], id: bytes) -> None:
        self.commands.append(("xadd", stream, id, fields))


class Redis:
    """``transaction`` as redis-py runs it: the function is called with a pipeline that watches."""

    def __init__(self, existing: list[Entry]) -> None:
        self.pipe = Pipe(existing)
        self.watched: tuple[str, ...] = ()

    def transaction(self, function: Any, *watches: str) -> None:
        self.watched = watches
        function(self.pipe)


# Deleted and written in two steps, the stream is empty for a moment, and an entry the
# service writes in between is either lost or older than the entries written after it.
def test_the_stream_is_deleted_and_written_again_in_one_watched_transaction() -> None:
    recorded = [written_by_the_service(b"1797664448136-0")]
    r: Any = Redis(recorded)
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z")))

    assert backfill_portfolio.rebuild(r, days) == (1, 1, 0)

    assert r.watched == ("portfolio",)
    assert [command[0] for command in r.pipe.commands] == ["multi", "delete", "xadd", "xadd"]
    assert r.pipe.commands[2][2] == b"1776546000000-0"
    assert r.pipe.commands[3][2:] == recorded[0]


def test_a_dry_run_counts_and_writes_nothing() -> None:
    r: Any = Redis([backfilled(f"{FIRST}-0".encode()), written_by_the_service(b"1797664448136-0")])
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z"), point("2026-04-19T21:00:00Z")))

    assert backfill_portfolio.rebuild(r, days, dry_run=True) == (1, 2, 1)
    assert r.pipe.commands == []


def test_without_a_history_the_stream_is_not_touched(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(backfill_portfolio, "ask", lambda: {"ok": False, "error": {"code": "no_session"}})
    monkeypatch.setattr(backfill_portfolio, "connect", lambda: pytest.fail("Redis was reached"))
    monkeypatch.setattr("sys.argv", ["backfill_portfolio.py"])

    assert backfill_portfolio.main() == 1
    assert "login_required" in capsys.readouterr().err


def test_a_redis_that_fails_is_reported_and_not_raised(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    class Unreachable:
        def transaction(self, *_arguments: Any) -> None:
            raise redis.exceptions.ConnectionError("down")

    monkeypatch.setattr(backfill_portfolio, "ask", lambda: chart(point("2026-04-18T21:00:00Z")))
    monkeypatch.setattr(backfill_portfolio, "connect", Unreachable)
    monkeypatch.setattr("sys.argv", ["backfill_portfolio.py"])

    assert backfill_portfolio.main() == 1
    assert "as it was" in capsys.readouterr().err
