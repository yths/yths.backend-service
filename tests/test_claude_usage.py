import datetime
import json
import pathlib
from typing import Any, Never
from unittest.mock import Mock

import pytest

import jobs
from jobs import claude_usage

NOW = datetime.datetime(2026, 11, 15, 13, 0, tzinfo=datetime.UTC)
ACCOUNT = "00000000-0000-0000-0000-000000000001"


def config(
    fetched: datetime.datetime = NOW - datetime.timedelta(minutes=1),
    session_reset: str = "2026-11-15T14:00:00+00:00",
    account: str | None = ACCOUNT,
    cache_account: str | None = ACCOUNT,
) -> dict[str, Any]:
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


def test_a_fresh_cache_is_available_with_countdowns() -> None:
    measurement = claude_usage.build_measurement(config(), NOW)
    assert measurement["available"] is True
    assert measurement["stale"] is False
    assert measurement["age"] == 60
    session = measurement["limits"][0]
    assert (session["kind"], session["percent"], session["resets_in"]) == ("session", 42, 3600)
    assert measurement["five_hour"]["resets_in"] == 3600
    assert measurement["extra_usage"] == {"is_enabled": False}


def test_nothing_identifying_is_published() -> None:
    published = json.dumps(claude_usage.build_measurement(config(), NOW))
    assert ACCOUNT not in published
    assert "someone@example.com" not in published


def test_an_old_fetch_is_stale() -> None:
    old = config(fetched=NOW - claude_usage.STALE_AFTER - datetime.timedelta(seconds=1))
    assert claude_usage.build_measurement(old, NOW)["stale"] is True


def test_a_window_that_has_reset_since_the_fetch_is_stale() -> None:
    passed = config(session_reset="2026-11-15T12:59:00+00:00")
    assert claude_usage.build_measurement(passed, NOW)["stale"] is True


def test_figures_for_a_previous_login_are_not_shown() -> None:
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
def test_missing_or_malformed_caches_are_unavailable(given: object, reason: str) -> None:
    assert claude_usage.build_measurement(given, NOW) == {"available": False, "reason": reason}


def test_the_config_dir_override_is_honoured(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert claude_usage.config_path() == str(tmp_path / ".claude.json")


def test_an_absent_config_reads_as_none(tmp_path: pathlib.Path) -> None:
    assert claude_usage.read_config(str(tmp_path / "missing.json")) is None


def test_the_job_publishes_to_the_claude_usage_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_usage, "read_config", config)
    r = Mock()
    claude_usage.run(r)
    args, kwargs = r.xadd.call_args
    assert args[0] == "claude_usage"
    assert kwargs == {"maxlen": jobs.STREAM_MAXLEN, "approximate": True}
    assert json.loads(args[1]["measurement"])["available"] is True


def test_a_torn_read_publishes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def torn() -> Never:
        raise ValueError("Expecting value")
    monkeypatch.setattr(claude_usage, "read_config", torn)
    r = Mock()
    claude_usage.run(r)
    r.xadd.assert_not_called()
