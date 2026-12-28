import json
import subprocess
from typing import Any, Never
from unittest.mock import Mock

import pytest

from jobs import portfolio

ACCOUNT = "account-1"
PORTFOLIO = "portfolio-1"

#: What sc 1.4.0 prints, logged out, for ``sc broker overview --json``. Verbatim.
NO_SESSION = json.loads(
    '{"ok":false,"command":"broker.overview","error":{"code":"no_session","message":"No active session. '
    'Run \'sc login\'."},"hints":["Run \'sc login\' first to create a session."]}'
)


def overview(**valuation: Any) -> dict[str, Any]:
    """A successful envelope, in the shape sc 1.4.0 builds it."""
    return {
        "ok": True,
        "command": "broker.overview",
        "data": {
            "account_id": ACCOUNT,
            "portfolio_id": PORTFOLIO,
            "resolution": {"account": "auto_session_person_id", "portfolio": "auto_resolve"},
            "result": {
                "account_id": ACCOUNT,
                "portfolio_id": PORTFOLIO,
                "valuation": {"total": 1234.56, "securities": 1200.0, "crypto": 34.56, **valuation},
                "timestamps": {
                    "valuation_timestamp_utc": "2026-03-10T19:25:29Z",
                    "inventory_timestamp_utc": "2026-03-10T18:00:00Z",
                },
                "performance": [
                    {"timeframe": "INTRADAY", "simpleAbsoluteReturn": -3.5},
                    {"timeframe": "YEAR_TO_DATE", "simpleAbsoluteReturn": 120},
                ],
            },
        },
    }


def failure(code: str, message: str = "") -> dict[str, Any]:
    return {"ok": False, "command": "broker.overview", "error": {"code": code, "message": message}}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_an_overview_becomes_a_reading() -> None:
    assert portfolio.build_measurement(overview()) == {
        "available": True,
        "total": 1234.56,
        "securities": 1200.0,
        "crypto": 34.56,
        "valued_at": "2026-03-10T19:25:29Z",
        "returns": {"intraday": -3.5, "year_to_date": 120.0},
    }


# The ids name the brokerage account, and every local process can read the stream.
def test_nothing_identifying_is_published() -> None:
    published = json.dumps(portfolio.build_measurement(overview()))
    assert ACCOUNT not in published
    assert PORTFOLIO not in published


# sc documents that an amount is a number or a decimal string, depending on the backend.
def test_decimal_strings_are_read_as_numbers() -> None:
    measurement = portfolio.build_measurement(overview(total="1234.56", crypto=None))
    assert measurement["total"] == 1234.56
    assert measurement["crypto"] is None


# A reading without a total would be recorded as a portfolio worth nothing.
@pytest.mark.parametrize("total", [None, "n/a", True, float("nan")])
def test_an_overview_without_a_total_is_a_bad_response(total: object) -> None:
    assert portfolio.build_measurement(overview(total=total)) == {"available": False, "reason": "bad_response"}


@pytest.mark.parametrize("envelope", [None, [], "sc: command not found", {"ok": True}, {"ok": False}])
def test_an_answer_that_is_no_envelope_is_a_bad_response(envelope: object) -> None:
    assert portfolio.build_measurement(envelope) == {"available": False, "reason": "bad_response"}


def test_a_missing_session_asks_for_a_login() -> None:
    assert portfolio.build_measurement(NO_SESSION) == {"available": False, "reason": "login_required"}


# The weekly case: the session reached its seven days and sc can no longer refresh it.
def test_an_expired_session_asks_for_a_login() -> None:
    measurement = portfolio.build_measurement(failure("refresh_relogin_required"))
    assert measurement == {"available": False, "reason": "login_required"}


# sc's codes are its own to change; one this module has never seen must not raise.
def test_an_unknown_error_code_is_published_as_an_error() -> None:
    assert portfolio.build_measurement(failure("something_new")) == {"available": False, "reason": "error"}


def test_a_reading_is_published() -> None:
    sampler = portfolio.Sampler(ask=overview)
    assert sampler.sample() == portfolio.build_measurement(overview())


# An outage recorded as an entry would replace the last reading a client shows, and put a
# hole in the record that looks like data.
@pytest.mark.parametrize("code", ["network_error", "backend_http_error", "refresh_retryable", "timed_out"])
def test_a_failure_that_mends_itself_publishes_nothing(code: str) -> None:
    assert portfolio.Sampler(ask=lambda: failure(code)).sample() is None


def test_a_failure_somebody_has_to_mend_is_published() -> None:
    assert portfolio.Sampler(ask=lambda: NO_SESSION).sample() == {"available": False, "reason": "login_required"}


# sc does not wait out a rate limit itself: without this the job asks again every tick.
def test_a_rate_limit_is_waited_out_for_as_long_as_it_says() -> None:
    clock = Clock()
    ask = Mock(return_value=failure("rate_limited", "RATE_LIMITED: backend rate limit exceeded; retry after 600s"))
    sampler = portfolio.Sampler(ask=ask, clock=clock)

    assert sampler.sample() is None
    clock.now += 599
    assert sampler.sample() is None
    assert ask.call_count == 1

    clock.now += 1
    ask.return_value = overview()
    sample = sampler.sample()
    assert sample is not None
    assert sample["available"] is True


def test_a_rate_limit_without_a_delay_backs_off() -> None:
    envelope = failure("rate_limited", "RATE_LIMITED: backend rate limit exceeded during BrokerOverview; retry later")
    assert portfolio.retry_after(envelope) == portfolio.BACK_OFF


# An expired login lasts until somebody is back at the machine: one line, not one per tick.
def test_a_lasting_failure_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    sampler = portfolio.Sampler(ask=lambda: NO_SESSION)
    with caplog.at_level("INFO", logger="jobs.portfolio"):
        for _ in range(3):
            sampler.sample()
    assert [record.levelname for record in caplog.records] == ["WARNING"]
    assert "login_required" in caplog.text


def test_without_sc_the_stream_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BACKEND_SCALABLE_CLI", raising=False)
    monkeypatch.setattr("jobs.portfolio.shutil.which", lambda name: None)
    assert portfolio.build_measurement(portfolio.ask()) == {"available": False, "reason": "not_installed"}


def test_the_configured_sc_is_run_and_its_answer_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def run(argv: list[str], timeout: float, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        # Exit code 20, as sc exits when it reports a failure in its envelope.
        return subprocess.CompletedProcess(argv, 20, json.dumps(NO_SESSION) + "\n", "")

    monkeypatch.setenv("BACKEND_SCALABLE_CLI", "/opt/scalable/sc")
    monkeypatch.setattr("jobs.portfolio.subprocess_safe.run", run)
    assert portfolio.ask() == NO_SESSION
    assert calls == [["/opt/scalable/sc", "broker", "overview", "--include-year-to-date", "--json"]]


def test_a_hung_sc_is_an_outage_not_a_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(argv: list[str], timeout: float, **kwargs: Any) -> Never:
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setenv("BACKEND_SCALABLE_CLI", "/opt/scalable/sc")
    monkeypatch.setattr("jobs.portfolio.subprocess_safe.run", run)
    assert portfolio.Sampler(ask=portfolio.ask).sample() is None


# /usr/bin/sc is also the name of a spreadsheet calculator, which prints no JSON.
def test_another_program_called_sc_is_a_bad_response(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(argv: list[str], timeout: float, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1, "usage: sc [-acemnoqrvx]\n", "")

    monkeypatch.setenv("BACKEND_SCALABLE_CLI", "/usr/bin/sc")
    monkeypatch.setattr("jobs.portfolio.subprocess_safe.run", run)
    assert portfolio.build_measurement(portfolio.ask()) == {"available": False, "reason": "bad_response"}


def test_run_publishes_to_the_portfolio_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    published = Mock()
    monkeypatch.setattr(portfolio, "_sampler", portfolio.Sampler(ask=overview))
    monkeypatch.setattr(portfolio, "publish", published)
    r = Mock()
    portfolio.run(r)
    published.assert_called_once_with(r, "portfolio", portfolio.build_measurement(overview()))


def test_run_leaves_the_stream_alone_during_an_outage(monkeypatch: pytest.MonkeyPatch) -> None:
    published = Mock()
    monkeypatch.setattr(portfolio, "_sampler", portfolio.Sampler(ask=lambda: failure("network_error")))
    monkeypatch.setattr(portfolio, "publish", published)
    portfolio.run(Mock())
    published.assert_not_called()
