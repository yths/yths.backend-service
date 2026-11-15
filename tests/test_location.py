import json
from typing import Any
from unittest.mock import Mock

import pytest

from jobs import location


def test_the_location_records_whether_it_was_taken_through_the_vpn(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = iter([
        {"loc": "28.0996,-16.6810", "ip": "192.0.2.1", "timezone": "Atlantic/Canary"},
        {"results": {"sunrise": "07:24:14", "sunset": "18:18:08"}},
    ])
    monkeypatch.setattr(location.requests, "get",
                        lambda *_a, **_k: Mock(json=lambda: next(responses)))
    monkeypatch.setattr(location.vpn, "connected", lambda: True)
    r = Mock()
    location.run(r, token="token")
    measurement = json.loads(r.xadd.call_args[0][1]["measurement"])
    assert measurement["timezone"] == "Atlantic/Canary"
    assert measurement["vpn"] is True


# The token was interpolated into the URL, where request and proxy logs record it.
def test_the_token_is_sent_as_a_header_not_in_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    responses = iter([
        {"loc": "1.0,2.0", "ip": "192.0.2.1", "timezone": "UTC"},
        {"results": {"sunrise": "06:00:00", "sunset": "18:00:00"}},
    ])

    def get(url: str, **kwargs: Any) -> Mock:
        calls.append((url, kwargs))
        return Mock(json=lambda: next(responses))
    monkeypatch.setattr(location.requests, "get", get)
    monkeypatch.setattr(location.vpn, "connected", lambda: False)
    location.run(Mock(), token="secret")
    url, kwargs = calls[0]
    assert "secret" not in url
    assert kwargs["headers"] == {"Authorization": "Bearer secret"}


def test_a_failed_lookup_publishes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(location.requests, "get", lambda *_a, **_k: Mock(json=dict))
    r = Mock()
    location.run(r, token="token")
    r.xadd.assert_not_called()
