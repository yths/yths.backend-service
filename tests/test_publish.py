import json
from collections.abc import Iterator
from unittest.mock import Mock

import pytest
import redis.exceptions

import jobs


# The cap is read once per stream and kept; a test that sets a variable needs it read again.
@pytest.fixture(autouse=True)
def fresh_configuration(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(jobs, "_connection", jobs._Connection())
    jobs.maxlen.cache_clear()
    yield
    jobs.maxlen.cache_clear()


def test_an_entry_is_one_measurement_field_holding_json() -> None:
    r = Mock()
    jobs.publish(r, "vpn", {"connected": True})
    (stream, fields), kwargs = r.xadd.call_args
    assert stream == "vpn"
    assert json.loads(fields["measurement"]) == {"connected": True}
    assert kwargs == {"maxlen": jobs.STREAM_MAXLEN, "approximate": True}


def test_a_stream_can_have_a_cap_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND_STREAM_MAXLEN_PORTFOLIO", "1000000")
    assert jobs.maxlen("portfolio") == 1000000
    assert jobs.maxlen("audio") == jobs.STREAM_MAXLEN


def test_one_variable_caps_every_stream_and_the_stream_s_own_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BACKEND_STREAM_MAXLEN", "500")
    monkeypatch.setenv("BACKEND_STREAM_MAXLEN_AUDIO", "60")
    assert jobs.maxlen("vpn") == 500
    assert jobs.maxlen("health") == 500
    assert jobs.maxlen("audio") == 60


def test_health_keeps_less_than_the_default() -> None:
    assert jobs.maxlen("health") == jobs.MAXLEN["health"] < jobs.STREAM_MAXLEN


# XADD MAXLEN 0 empties the stream on every write, and a typo must not stop the service.
@pytest.mark.parametrize("value", ["0", "-5", "many", "1e6", " "])
def test_a_cap_that_is_no_number_of_entries_is_ignored(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("BACKEND_STREAM_MAXLEN_AUDIO", value)
    assert jobs.maxlen("audio") == jobs.STREAM_MAXLEN


# Each job raised in its own thread on every tick: several tracebacks a second in the
# journal for as long as Redis was away.
@pytest.mark.parametrize("error", [redis.exceptions.ConnectionError("refused"), redis.exceptions.TimeoutError("slow")])
def test_an_unreachable_redis_is_said_once_and_its_return_once(
    caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    r = Mock()
    with caplog.at_level("INFO", logger="jobs"):
        r.xadd.side_effect = error
        for stream in ("audio", "vpn", "audio"):
            jobs.publish(r, stream, {})
        r.xadd.side_effect = None
        for stream in ("audio", "vpn"):
            jobs.publish(r, stream, {})
    assert [record.levelname for record in caplog.records] == ["WARNING", "INFO"]
    assert "lost Redis" in caplog.records[0].getMessage()
    assert "back" in caplog.records[1].getMessage()


def test_a_second_outage_is_said_again(caplog: pytest.LogCaptureFixture) -> None:
    r = Mock()
    with caplog.at_level("WARNING", logger="jobs"):
        for side_effect in (redis.exceptions.ConnectionError(), None, redis.exceptions.ConnectionError()):
            r.xadd.side_effect = side_effect
            jobs.publish(r, "audio", {})
    assert len(caplog.records) == 2


# A reachable Redis refusing the write is a defect to see in full, not an outage to wait out.
def test_a_refused_write_still_raises() -> None:
    r = Mock()
    r.xadd.side_effect = redis.exceptions.ResponseError("WRONGTYPE")
    with pytest.raises(redis.exceptions.ResponseError):
        jobs.publish(r, "audio", {})
