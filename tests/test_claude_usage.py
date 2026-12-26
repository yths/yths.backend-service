import datetime
import json
import time
from unittest.mock import patch

import pytest
import requests

from jobs import claude_usage

_RESET = "2026-08-09T10:50:00+00:00"
_RESET_TS = datetime.datetime.fromisoformat(_RESET).timestamp()

# Trimmed from a real response. Guards the two things a schema change would
# break silently: `utilization` is already a 0-100 percent, and unreleased
# windows arrive as explicit nulls rather than being absent.
_LIVE_SAMPLE = {
    "five_hour": {
        "utilization": 87.0,
        "resets_at": _RESET,
        "limit_dollars": None,
    },
    "seven_day": {"utilization": 44.0, "resets_at": "2026-08-12T15:00:00+00:00"},
    "seven_day_opus": None,
    "extra_usage": {"is_enabled": False, "utilization": None},
    "limits": [
        {"kind": "session", "group": "session", "percent": 87, "resets_at": _RESET},
    ],
    "member_dashboard_available": False,
}


class _FakeResponse:
    def __init__(self, payload=None, error=None):
        self._payload = payload
        self._error = error

    def raise_for_status(self):
        if self._error is not None:
            raise self._error

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _write(tmp_path, content):
    path = tmp_path / "credentials.json"
    path.write_text(content)
    return str(path)


def test_read_access_token_returns_token_and_expiry(tmp_path):
    path = _write(
        tmp_path,
        json.dumps({"claudeAiOauth": {"accessToken": "abc", "expiresAt": 1786282593246}}),
    )
    assert claude_usage.read_access_token(path) == ("abc", 1786282593246)


def test_read_access_token_without_expiry(tmp_path):
    path = _write(tmp_path, json.dumps({"claudeAiOauth": {"accessToken": "abc"}}))
    assert claude_usage.read_access_token(path) == ("abc", None)


def test_read_access_token_missing_file(tmp_path):
    assert claude_usage.read_access_token(str(tmp_path / "absent.json")) == (None, None)


def test_read_access_token_malformed_json(tmp_path):
    assert claude_usage.read_access_token(_write(tmp_path, "{not json")) == (None, None)


def test_read_access_token_without_oauth_block(tmp_path):
    assert claude_usage.read_access_token(_write(tmp_path, "{}")) == (None, None)


def test_read_access_token_with_empty_token(tmp_path):
    path = _write(tmp_path, json.dumps({"claudeAiOauth": {"accessToken": ""}}))
    assert claude_usage.read_access_token(path) == (None, None)


def test_is_expired_true_for_past_expiry():
    assert claude_usage.is_expired(1_000_000, now=1001) is True


def test_is_expired_false_for_future_expiry():
    assert claude_usage.is_expired(2_000_000, now=1000) is False


def test_is_expired_false_when_expiry_absent():
    assert claude_usage.is_expired(None, now=1000) is False


def test_fetch_sends_oauth_headers():
    captured = {}

    def fake_get(url, headers=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        return _FakeResponse({"five_hour": None})

    with patch("jobs.claude_usage.requests.get", side_effect=fake_get):
        assert claude_usage.fetch("tok-123") == {"five_hour": None}
    assert captured["url"] == claude_usage.USAGE_URL
    assert captured["headers"]["Authorization"] == "Bearer tok-123"
    assert captured["headers"]["anthropic-beta"] == "oauth-2025-04-20"


def test_fetch_propagates_http_error():
    with patch(
        "jobs.claude_usage.requests.get",
        return_value=_FakeResponse(error=requests.exceptions.HTTPError()),
    ), pytest.raises(requests.exceptions.HTTPError):
        claude_usage.fetch("tok")


def test_fetch_propagates_non_json_body():
    with patch(
        "jobs.claude_usage.requests.get",
        return_value=_FakeResponse(payload=ValueError("no json")),
    ), pytest.raises(ValueError):
        claude_usage.fetch("tok")


def test_seconds_until_future_timestamp():
    assert claude_usage._seconds_until(_RESET, _RESET_TS - 600) == 600


def test_seconds_until_clamps_past_timestamp():
    assert claude_usage._seconds_until(_RESET, _RESET_TS + 600) == 0


def test_seconds_until_assumes_utc_when_naive():
    assert claude_usage._seconds_until("2026-08-09T10:50:00", _RESET_TS - 600) == 600


def test_seconds_until_unparseable_value():
    assert claude_usage._seconds_until("not a timestamp", _RESET_TS) is None


def test_seconds_until_missing_value():
    assert claude_usage._seconds_until(None, _RESET_TS) is None


def test_stamp_leaves_utilization_untouched():
    # The endpoint already returns 0-100. Scaling it here would report 8700%.
    result = claude_usage.stamp(_LIVE_SAMPLE, _RESET_TS - 600, 60, now=_RESET_TS - 600)
    assert result["five_hour"]["utilization"] == 87.0
    assert result["seven_day"]["utilization"] == 44.0
    assert result["limits"][0]["percent"] == 87


def test_stamp_adds_countdown_to_windows():
    result = claude_usage.stamp(_LIVE_SAMPLE, _RESET_TS - 600, 60, now=_RESET_TS - 600)
    assert result["five_hour"]["resets_in"] == 600


def test_stamp_adds_countdown_inside_limits_list():
    result = claude_usage.stamp(_LIVE_SAMPLE, _RESET_TS - 600, 60, now=_RESET_TS - 600)
    assert result["limits"][0]["resets_in"] == 600


def test_stamp_countdown_follows_now_not_fetch_time():
    # A cached payload's utilization goes stale, but its reset time is absolute
    # wall-clock, so the countdown has to keep ticking down regardless.
    payload = {"five_hour": {"utilization": 87.0, "resets_at": _RESET}}
    early = claude_usage.stamp(payload, _RESET_TS - 900, 60, now=_RESET_TS - 900)
    late = claude_usage.stamp(payload, _RESET_TS - 900, 60, now=_RESET_TS - 300)
    assert early["five_hour"]["resets_in"] == 900
    assert late["five_hour"]["resets_in"] == 300
    assert late["stale"] is True


def test_stamp_leaves_countdown_none_when_reset_is_null():
    payload = {"nimbus_quill": {"utilization": 0.0, "resets_at": None}}
    result = claude_usage.stamp(payload, 1000, 60, now=1000)
    assert result["nimbus_quill"]["resets_in"] is None


def test_stamp_passes_unknown_and_null_fields_through():
    result = claude_usage.stamp(_LIVE_SAMPLE, 1000, 60, now=1000)
    assert result["member_dashboard_available"] is False
    assert result["seven_day_opus"] is None
    assert result["extra_usage"] == {"is_enabled": False, "utilization": None}


def test_stamp_does_not_mutate_the_cached_payload():
    payload = {"five_hour": {"utilization": 87.0, "resets_at": _RESET}}
    claude_usage.stamp(payload, _RESET_TS, 60, now=_RESET_TS)
    assert "resets_in" not in payload["five_hour"]


def test_stamp_marks_fresh_reading():
    assert claude_usage.stamp({}, 1000, 60, now=1030) == {
        "available": True,
        "stale": False,
        "age": 30,
    }


def test_stamp_marks_stale_reading_past_threshold():
    result = claude_usage.stamp({}, 1000, 60, now=1061)
    assert result["stale"] is True
    assert result["age"] == 61


def test_stamp_clamps_negative_age_from_clock_skew():
    assert claude_usage.stamp({}, 1000, 60, now=900)["age"] == 0


def test_stamp_metadata_wins_over_colliding_payload_key():
    assert claude_usage.stamp({"age": 999}, 1000, 60, now=1000)["age"] == 0


def test_stamp_handles_non_dict_payload():
    assert claude_usage.stamp(None, 1000, 60, now=1000) == {
        "available": True,
        "stale": False,
        "age": 0,
    }


# ---------- rate limiting ----------

def _reset_throttle():
    claude_usage._throttle["seconds"] = 0.0
    claude_usage._throttle["until"] = 0.0


class _Headers(dict):
    """A response carrying only the headers the backoff reads."""

    def __init__(self, retry_after=None):
        super().__init__()
        self.headers = {} if retry_after is None else {"Retry-After": retry_after}
        self.status_code = 429


def test_retry_after_zero_is_not_taken_literally():
    # The usage endpoint sends `Retry-After: 0` with its 429 — "retry immediately" from a
    # server that is refusing to answer. Obeying it is how the job came to spend three of
    # every four requests being rejected.
    _reset_throttle()
    assert claude_usage._backoff_seconds(_Headers("0")) == claude_usage.INTERVAL


def test_a_positive_retry_after_is_honoured():
    _reset_throttle()
    assert claude_usage._backoff_seconds(_Headers("45")) == 45


def test_an_absent_retry_after_falls_back_to_the_interval():
    _reset_throttle()
    assert claude_usage._backoff_seconds(_Headers()) == claude_usage.INTERVAL


def test_an_unparseable_retry_after_falls_back_to_the_interval():
    _reset_throttle()
    assert claude_usage._backoff_seconds(_Headers("soon")) == claude_usage.INTERVAL


def test_the_backoff_doubles_while_rejections_continue():
    _reset_throttle()
    claude_usage._throttle["seconds"] = claude_usage.INTERVAL
    assert claude_usage._backoff_seconds(_Headers("0")) == claude_usage.INTERVAL * 2


def test_the_backoff_is_capped():
    _reset_throttle()
    claude_usage._throttle["seconds"] = claude_usage.MAX_BACKOFF
    assert claude_usage._backoff_seconds(_Headers("0")) == claude_usage.MAX_BACKOFF


def test_a_stated_retry_after_is_capped_too():
    _reset_throttle()
    assert claude_usage._backoff_seconds(_Headers("99999")) == claude_usage.MAX_BACKOFF


def test_a_throttled_tick_makes_no_request():
    # The whole point: while the endpoint's rejection stands, the job publishes but does not
    # ask. A request here is one the server has already said it will refuse.
    _reset_throttle()
    claude_usage._throttle["until"] = time.monotonic() + 60
    with patch("jobs.claude_usage.requests.get") as get:
        assert claude_usage._poll() == "rate_limited"
    get.assert_not_called()


def test_a_rejection_still_publishes_the_cached_reading():
    # A consumer cannot tell an absent entry from a dead service, so being rate limited has
    # to look like a flagged reading rather than silence.
    _reset_throttle()
    claude_usage._cache["payload"] = {"five_hour": {"utilization": 87.0}}
    claude_usage._cache["fetched_at"] = time.time()
    claude_usage._throttle["until"] = time.monotonic() + 60
    measurement = claude_usage.collect({})
    assert measurement["reason"] == "rate_limited"
    assert measurement["five_hour"]["utilization"] == 87.0
    claude_usage._cache.clear()


def test_a_success_clears_the_backoff():
    _reset_throttle()
    claude_usage._throttle["seconds"] = 240.0
    claude_usage._throttle["until"] = time.monotonic() - 1
    with patch("jobs.claude_usage.requests.get", return_value=_FakeResponse({"five_hour": None})):
        assert claude_usage._poll() is None
    assert claude_usage._throttle == {"seconds": 0.0, "until": 0.0}
    claude_usage._cache.clear()


def test_a_429_arms_the_backoff():
    _reset_throttle()
    error = requests.exceptions.HTTPError()
    error.response = _Headers("0")
    with patch("jobs.claude_usage.requests.get", return_value=_FakeResponse(error=error)):
        assert claude_usage._poll() == "http_429"
    assert claude_usage._throttle["seconds"] == claude_usage.INTERVAL
    assert claude_usage._throttled() is True
    _reset_throttle()


def test_staleness_outlasts_the_endpoints_own_refresh_window():
    # STALE_AFTER was 60 s against an endpoint that refreshes every 120, so a perfectly
    # healthy reading was flagged stale for half of every cycle and the cell flickered.
    assert claude_usage.STALE_AFTER > claude_usage.INTERVAL
