from typing import Any
from unittest.mock import Mock

import pytest
import redis.exceptions

import backfill_portfolio
import stream_rebuild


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


# How the days get in among the service's entries is stream_rebuild's, and tested with it.
def test_the_days_go_into_the_portfolio_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    rebuild = Mock(return_value=(3, 1, 0))
    monkeypatch.setattr(stream_rebuild, "rebuild", rebuild)
    r: Any = object()
    days = backfill_portfolio.history(chart(point("2026-04-18T21:00:00Z")))

    assert backfill_portfolio.rebuild(r, days, dry_run=True) == (3, 1, 0)

    rebuild.assert_called_once_with(r, "portfolio", days, dry_run=True)


def test_without_a_history_the_stream_is_not_touched(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    monkeypatch.setattr(backfill_portfolio, "ask", lambda: {"ok": False, "error": {"code": "no_session"}})
    monkeypatch.setattr(stream_rebuild, "connect", lambda: pytest.fail("Redis was reached"))
    monkeypatch.setattr("sys.argv", ["backfill_portfolio.py"])

    assert backfill_portfolio.main() == 1
    assert "login_required" in capsys.readouterr().err


def test_a_redis_that_fails_is_reported_and_not_raised(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    class Unreachable:
        def transaction(self, *_arguments: Any) -> None:
            raise redis.exceptions.ConnectionError("down")

    monkeypatch.setattr(backfill_portfolio, "ask", lambda: chart(point("2026-04-18T21:00:00Z")))
    monkeypatch.setattr(stream_rebuild, "connect", Unreachable)
    monkeypatch.setattr("sys.argv", ["backfill_portfolio.py"])

    assert backfill_portfolio.main() == 1
    assert "as it was" in capsys.readouterr().err
