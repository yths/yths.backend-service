import json
from unittest.mock import Mock

import monitor


def test_the_location_records_whether_it_was_taken_through_the_vpn(monkeypatch):
    responses = iter([
        {"loc": "28.0996,-16.6810", "ip": "192.0.2.1", "timezone": "Atlantic/Canary"},
        {"results": {"sunrise": "07:24:14", "sunset": "18:18:08"}},
    ])
    monkeypatch.setattr(monitor.requests, "get",
                        lambda *_a, **_k: Mock(json=lambda: next(responses)))
    monkeypatch.setattr(monitor, "vpn_connected", lambda: True)
    r = Mock()
    monitor.job_location(r, token="token")
    measurement = json.loads(r.xadd.call_args[0][1]["measurement"])
    assert measurement["timezone"] == "Atlantic/Canary"
    assert measurement["vpn"] is True
