import datetime
import json
from unittest.mock import Mock

import pytest

import claude_usage
import monitor

NOW = datetime.datetime(2026, 11, 15, 13, 0, tzinfo=datetime.timezone.utc)
ACCOUNT = "00000000-0000-0000-0000-000000000001"


def config(fetched=NOW - datetime.timedelta(minutes=1), session_reset="2026-11-15T14:00:00+00:00",
           account=ACCOUNT, cache_account=ACCOUNT):
    return {
        "oauthAccount": {"accountUuid": account, "emailAddress": "someone@example.com"},
        "cachedUsageUtilization": {
            "fetchedAtMs": int(fetched.timestamp() * 1000),
            "accountUuid": cache_account,
            "utilization": {
                "five_hour": {"utilization": 42, "resets_at": session_reset},
                "seven_day": {"utilization": 7, "resets_at": "2026-11-18T15:00:00+00:00"},
                "extra_usage": {"is_enabled": False},
                "limits": [
                    {"kind": "session", "percent": 42, "severity": "normal",
                     "resets_at": session_reset},
                    {"kind": "weekly_all", "percent": 7, "severity": "normal",
                     "resets_at": "2026-11-18T15:00:00+00:00"},
                ],
            },
        },
    }


def test_a_fresh_cache_is_available_with_countdowns():
    measurement = claude_usage.build_measurement(config(), NOW)
    assert measurement["available"] is True
    assert measurement["stale"] is False
    assert measurement["age"] == 60
    session = measurement["limits"][0]
    assert (session["kind"], session["percent"], session["resets_in"]) == ("session", 42, 3600)
    assert measurement["five_hour"]["resets_in"] == 3600
    assert measurement["extra_usage"] == {"is_enabled": False}


def test_nothing_identifying_is_published():
    published = json.dumps(claude_usage.build_measurement(config(), NOW))
    assert ACCOUNT not in published
    assert "someone@example.com" not in published


def test_an_old_fetch_is_stale():
    old = config(fetched=NOW - claude_usage.STALE_AFTER - datetime.timedelta(seconds=1))
    assert claude_usage.build_measurement(old, NOW)["stale"] is True


def test_a_window_that_has_reset_since_the_fetch_is_stale():
    passed = config(session_reset="2026-11-15T12:59:00+00:00")
    assert claude_usage.build_measurement(passed, NOW)["stale"] is True


def test_figures_for_a_previous_login_are_not_shown():
    switched = config(cache_account="00000000-0000-0000-0000-000000000002")
    assert claude_usage.build_measurement(switched, NOW) == {
        "available": False, "reason": "other_account",
    }


@pytest.mark.parametrize(
    ("given", "reason"),
    [
        (None, "no_config"),
        ({}, "no_cache"),
        ({"cachedUsageUtilization": {"utilization": []}}, "bad_response"),
    ],
)
def test_missing_or_malformed_caches_are_unavailable(given, reason):
    assert claude_usage.build_measurement(given, NOW) == {"available": False, "reason": reason}


def test_the_config_dir_override_is_honoured(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert claude_usage.config_path() == str(tmp_path / ".claude.json")


def test_an_absent_config_reads_as_none(tmp_path):
    assert claude_usage.read_config(str(tmp_path / "missing.json")) is None


def test_the_job_publishes_to_the_claude_usage_stream(monkeypatch):
    monkeypatch.setattr(claude_usage, "read_config", lambda: config())
    r = Mock()
    monitor.job_claude_usage(r)
    args, kwargs = r.xadd.call_args
    assert args[0] == "claude_usage"
    assert kwargs == {"maxlen": monitor.STREAM_MAXLEN, "approximate": True}
    assert json.loads(args[1]["measurement"])["available"] is True


def test_a_torn_read_publishes_nothing(monkeypatch):
    def torn():
        raise ValueError("Expecting value")
    monkeypatch.setattr(claude_usage, "read_config", torn)
    r = Mock()
    monitor.job_claude_usage(r)
    r.xadd.assert_not_called()
