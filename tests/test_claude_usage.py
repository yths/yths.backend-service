import datetime
import json
import pathlib
from typing import Any, Never
from unittest.mock import Mock

import pytest
import requests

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
                    {"kind": "session", "percent": 42, "severity": "normal", "resets_at": session_reset},
                    {
                        "kind": "weekly_all",
                        "percent": 7,
                        "severity": "normal",
                        "resets_at": "2026-11-18T15:00:00+00:00",
                    },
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
        "available": False,
        "reason": "other_account",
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
    assert claude_usage.config_path() == tmp_path / ".claude.json"


def test_an_absent_config_reads_as_none(tmp_path: pathlib.Path) -> None:
    assert claude_usage.read_config(tmp_path / "missing.json") is None


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> claude_usage.LiveUsage:
    """A fresh live source with no token, so job tests never reach the network."""
    source = claude_usage.LiveUsage(get=Mock(side_effect=AssertionError("no network in tests")))
    monkeypatch.setattr(claude_usage, "_live", source)
    monkeypatch.setattr(claude_usage, "read_token", lambda: None)
    return source


def test_the_job_publishes_to_the_claude_usage_stream(
    monkeypatch: pytest.MonkeyPatch,
    live: claude_usage.LiveUsage,
) -> None:
    monkeypatch.setattr(claude_usage, "read_config", config)
    r = Mock()
    claude_usage.run(r)
    args, kwargs = r.xadd.call_args
    assert args[0] == "claude_usage"
    assert kwargs == {"maxlen": jobs.STREAM_MAXLEN, "approximate": True}
    assert json.loads(args[1]["measurement"])["available"] is True


def test_a_torn_read_publishes_nothing(monkeypatch: pytest.MonkeyPatch, live: claude_usage.LiveUsage) -> None:
    def torn() -> Never:
        raise ValueError("Expecting value")

    monkeypatch.setattr(claude_usage, "read_config", torn)
    r = Mock()
    claude_usage.run(r)
    r.xadd.assert_not_called()


# ------------------------------------------------------------------ the live endpoint


USAGE = {"five_hour": {"utilization": 6, "resets_at": "2026-11-15T19:00:00+00:00"}, "limits": []}


def response(status: int = 200, body: object = USAGE, headers: dict[str, str] | None = None) -> Mock:
    answer = Mock(status_code=status, ok=200 <= status < 300, headers=headers or {})
    answer.json.return_value = body
    return answer


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def source(*answers: Mock) -> tuple[claude_usage.LiveUsage, Mock, Clock]:
    get, clock = Mock(side_effect=list(answers)), Clock()
    return claude_usage.LiveUsage(get=get, clock=clock), get, clock


def test_the_endpoint_is_asked_with_the_token_and_the_oauth_beta() -> None:
    live, get, _ = source(response())
    live.refresh("token-a", ACCOUNT)
    url, kwargs = get.call_args.args[0], get.call_args.kwargs
    assert url == claude_usage.USAGE_URL
    assert kwargs["headers"]["Authorization"] == "Bearer token-a"
    assert kwargs["headers"]["anthropic-beta"] == claude_usage.OAUTH_BETA
    assert kwargs["timeout"]
    assert live.latest is not None
    assert live.latest["utilization"] == USAGE and live.latest["accountUuid"] == ACCOUNT


def test_the_endpoint_is_asked_at_most_every_few_minutes() -> None:
    live, get, clock = source(response(), response())
    live.refresh("token-a", ACCOUNT)
    clock.now += claude_usage.FETCH_EVERY.total_seconds() - 1
    live.refresh("token-a", ACCOUNT)
    assert get.call_count == 1
    clock.now += 1
    live.refresh("token-a", ACCOUNT)
    assert get.call_count == 2


def test_without_a_usable_token_nothing_is_asked() -> None:
    live, get, _ = source()
    live.refresh(None, ACCOUNT)
    get.assert_not_called()


def test_a_refused_token_is_not_sent_again_but_a_new_one_is() -> None:
    live, get, _ = source(response(401), response())
    live.refresh("token-a", ACCOUNT)
    live.refresh("token-a", ACCOUNT)
    assert get.call_count == 1
    after_the_refusal = live.latest
    live.refresh("token-b", ACCOUNT)
    assert after_the_refusal is None
    assert get.call_count == 2 and live.latest is not None
    assert live.rejected is None


def refused(monkeypatch: pytest.MonkeyPatch, token: str | None = "token-a") -> dict[str, Any]:  # noqa: S107 -- a placeholder
    """Run the job once with a token the endpoint refuses, then with ``token`` in the file."""
    live = claude_usage.LiveUsage(get=Mock(return_value=response(401)))
    monkeypatch.setattr(claude_usage, "_live", live)
    monkeypatch.setattr(claude_usage, "read_token", lambda: "token-a")
    claude_usage.run(Mock())
    monkeypatch.setattr(claude_usage, "read_token", lambda: token)
    r = Mock()
    claude_usage.run(r)
    measurement: dict[str, Any] = json.loads(r.xadd.call_args.args[1]["measurement"])
    return measurement


def old_config() -> dict[str, Any]:
    return config(fetched=datetime.datetime.now(datetime.UTC) - datetime.timedelta(hours=2))


def current_config() -> dict[str, Any]:
    """A cache fetched just now, each of its windows resetting later than the real clock says."""
    now = datetime.datetime.now(datetime.UTC)
    later = (now + datetime.timedelta(hours=1)).isoformat()
    current = config(fetched=now, session_reset=later)
    utilization = current["cachedUsageUtilization"]["utilization"]
    for entry in (utilization["seven_day"], *utilization["limits"]):
        entry["resets_at"] = later
    return current


@pytest.mark.parametrize("read", [old_config, lambda: None])
def test_a_refused_token_is_the_reason_when_no_reading_is_current(
    monkeypatch: pytest.MonkeyPatch,
    read: Any,
) -> None:
    monkeypatch.setattr(claude_usage, "read_config", read)
    assert refused(monkeypatch) == {"available": False, "reason": "token_rejected"}


def test_a_refused_token_does_not_hide_a_reading_claude_code_just_made(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_usage, "read_config", current_config)
    measurement = refused(monkeypatch)
    assert measurement["available"] is True and measurement["stale"] is False


def test_an_expired_token_is_not_a_refused_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_usage, "read_config", old_config)
    measurement = refused(monkeypatch, token=None)
    assert measurement["available"] is True and measurement["stale"] is True


def test_rate_limiting_honours_retry_after() -> None:
    live, get, clock = source(response(429, headers={"Retry-After": "120"}), response())
    live.refresh("token-a", ACCOUNT)
    clock.now += 119
    live.refresh("token-a", ACCOUNT)
    assert get.call_count == 1
    clock.now += 1
    live.refresh("token-a", ACCOUNT)
    assert get.call_count == 2


@pytest.mark.parametrize(
    "failure",
    [requests.ConnectionError("down"), response(500), response(200, body=["not", "usage"])],
)
def test_a_failing_endpoint_backs_off_and_keeps_the_last_answer(failure: Any) -> None:
    live, get, clock = source(response(), failure, response())
    live.refresh("token-a", ACCOUNT)
    kept = live.latest
    clock.now += claude_usage.FETCH_EVERY.total_seconds()
    live.refresh("token-a", ACCOUNT)
    assert live.latest is kept
    clock.now += claude_usage.BACK_OFF.total_seconds() - 1
    live.refresh("token-a", ACCOUNT)
    assert get.call_count == 2


def test_the_newer_of_the_live_answer_and_the_cache_is_published() -> None:
    disk = config(fetched=NOW - datetime.timedelta(hours=2))
    fresh = {"fetchedAtMs": int(NOW.timestamp() * 1000), "accountUuid": ACCOUNT, "utilization": USAGE}
    measurement = claude_usage.build_measurement(claude_usage.newest_cache(disk, fresh), NOW)
    assert measurement["five_hour"]["utilization"] == 6 and measurement["stale"] is False
    older = {**fresh, "fetchedAtMs": int((NOW - datetime.timedelta(hours=3)).timestamp() * 1000)}
    assert claude_usage.newest_cache(disk, older) is disk


def test_a_live_answer_stands_in_for_a_missing_cache() -> None:
    fresh = {"fetchedAtMs": int(NOW.timestamp() * 1000), "accountUuid": None, "utilization": USAGE}
    assert claude_usage.build_measurement(claude_usage.newest_cache(None, fresh), NOW)["available"] is True


def write_credentials(
    path: pathlib.Path,
    token: str = "token-a",  # noqa: S107 -- a placeholder, not a secret
    expires: datetime.datetime | None = None,
) -> pathlib.Path:
    expires = expires or NOW + datetime.timedelta(hours=1)
    path.write_text(
        json.dumps(
            {
                "claudeAiOauth": {
                    "accessToken": token,
                    "refreshToken": "never-used",
                    "expiresAt": int(expires.timestamp() * 1000),
                }
            }
        )
    )
    return path


def test_a_valid_token_is_read(tmp_path: pathlib.Path) -> None:
    path = write_credentials(tmp_path / "c.json")
    assert claude_usage.read_token(path, now_ms=NOW.timestamp() * 1000) == "token-a"


def test_an_expiring_token_is_left_for_claude_code_to_refresh(tmp_path: pathlib.Path) -> None:
    path = write_credentials(tmp_path / "c.json", expires=NOW + datetime.timedelta(seconds=30))
    assert claude_usage.read_token(path, now_ms=NOW.timestamp() * 1000) is None


@pytest.mark.parametrize("content", [None, "not json", "[]", '{"claudeAiOauth": {}}'])
def test_unusable_credentials_are_no_token(tmp_path: pathlib.Path, content: str | None) -> None:
    path = tmp_path / "c.json"
    if content is not None:
        path.write_text(content)
    assert claude_usage.read_token(path) is None


def test_the_credentials_follow_the_config_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert claude_usage.credentials_path() == tmp_path / ".credentials.json"


def test_the_token_is_never_published(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    live = claude_usage.LiveUsage(get=Mock(return_value=response()))
    monkeypatch.setattr(claude_usage, "_live", live)
    monkeypatch.setattr(claude_usage, "read_config", config)
    monkeypatch.setattr(claude_usage, "read_token", lambda: "secret-token")
    r = Mock()
    claude_usage.run(r)
    assert "secret-token" not in r.xadd.call_args.args[1]["measurement"]
