import pathlib
from typing import Any
from unittest.mock import Mock

import pytest
import redis.exceptions

import backfill_withings
import stream_rebuild
import withings_login
from jobs import withings

#: 2027-01-15T08:00:00Z and the morning after.
FIRST, SECOND = 1800000000, 1800086400


def group(date: int, kind: int, value: int, unit: int = -3) -> dict[str, Any]:
    return {"attrib": 0, "date": date, "category": 1, "measures": [{"value": value, "type": kind, "unit": unit}]}


GROUPS = [group(SECOND, 1, 70100), group(FIRST, 1, 70250), group(FIRST, 10, 118, 0)]


# An entry of the stream is everything known at its moment. A past entry holding only what
# was measured then would be a state in which the blood pressure had vanished at a weigh-in.
def test_each_past_moment_is_the_stream_s_payload_at_the_time_it_was_measured() -> None:
    assert backfill_withings.history(GROUPS) == {
        FIRST * 1000: {
            "available": True,
            "measured_at": "2027-01-15T08:00:00+00:00",
            "metrics": {
                "systolic": {"value": 118.0, "measured_at": "2027-01-15T08:00:00+00:00"},
                "weight": {"value": 70.25, "measured_at": "2027-01-15T08:00:00+00:00"},
            },
            "backfilled": True,
        },
        SECOND * 1000: {
            "available": True,
            "measured_at": "2027-01-16T08:00:00+00:00",
            "metrics": {
                "systolic": {"value": 118.0, "measured_at": "2027-01-15T08:00:00+00:00"},
                "weight": {"value": 70.1, "measured_at": "2027-01-16T08:00:00+00:00"},
            },
            "backfilled": True,
        },
    }


# The service takes up a restart from the newest entry, backfilled or not, and has to read
# it as the state it would have published itself.
def test_a_past_entry_reads_back_as_the_state_the_service_would_hold() -> None:
    newest = backfill_withings.history(GROUPS)[SECOND * 1000]
    assert withings.state_of(newest) == {"weight": (SECOND, 70.1), "systolic": (FIRST, 118.0)}


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> dict[str, Mock]:
    """``main`` with an application, an account that answers ``GROUPS``, and no Redis."""
    mocks = {
        "fetch": Mock(return_value=(GROUPS, SECOND)),
        "rebuild": Mock(return_value=(4, 2, 0)),
        "connect": Mock(return_value="redis"),
    }
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["backfill_withings.py"])
    monkeypatch.setattr(withings_login, "read_credentials", lambda: ("app", "app-secret"))
    monkeypatch.setattr(withings, "fetch", mocks["fetch"])
    monkeypatch.setattr(stream_rebuild, "rebuild", mocks["rebuild"])
    monkeypatch.setattr(stream_rebuild, "connect", mocks["connect"])
    return mocks


def test_the_whole_history_goes_into_the_withings_stream(
    script: dict[str, Mock], capsys: pytest.CaptureFixture[str]
) -> None:
    assert backfill_withings.main() == 0

    tokens, client_id, client_secret, since = script["fetch"].call_args.args
    assert (client_id, client_secret, since) == ("app", "app-secret", 0)
    assert tokens.path == withings.state_path()
    script["rebuild"].assert_called_once_with(
        "redis", "withings", backfill_withings.history(GROUPS), dry_run=False
    )
    assert "2 put in" in capsys.readouterr().out


def test_a_dry_run_is_passed_on(script: dict[str, Mock], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["backfill_withings.py", "--dry-run"])
    assert backfill_withings.main() == 0
    assert script["rebuild"].call_args.kwargs == {"dry_run": True}


# Taking the entries out has to work when the login that put them in has ended.
def test_removing_asks_withings_nothing(script: dict[str, Mock], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["backfill_withings.py", "--remove"])

    assert backfill_withings.main() == 0

    script["fetch"].assert_not_called()
    script["rebuild"].assert_called_once_with("redis", "withings", {}, dry_run=False)


# With an empty past, a rebuild is --remove: a failed request would take out the entries of
# the run before it.
@pytest.mark.parametrize(
    "outcome",
    [withings.Unavailable("login_required", "no tokens"), withings.Unavailable("unreachable"), ([], SECOND)],
)
def test_without_a_history_the_stream_is_not_touched(
    script: dict[str, Mock], capsys: pytest.CaptureFixture[str], outcome: Any
) -> None:
    if isinstance(outcome, Exception):
        script["fetch"].side_effect = outcome
    else:
        script["fetch"].return_value = outcome

    assert backfill_withings.main() == 1

    script["connect"].assert_not_called()
    assert "left as it is" in capsys.readouterr().err


def test_without_an_application_withings_is_not_asked(
    script: dict[str, Mock], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(withings_login, "read_credentials", lambda: ("app", ""))

    assert backfill_withings.main() == 1

    script["fetch"].assert_not_called()
    assert "not_configured" in capsys.readouterr().err


def test_a_redis_that_fails_is_reported_and_not_raised(
    script: dict[str, Mock], capsys: pytest.CaptureFixture[str]
) -> None:
    script["rebuild"].side_effect = redis.exceptions.ConnectionError("down")

    assert backfill_withings.main() == 1

    assert "as it was" in capsys.readouterr().err
