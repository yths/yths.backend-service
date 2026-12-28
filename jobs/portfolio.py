"""What the Scalable Capital broker portfolio is worth, and what it has returned.

Asked of ``sc``, Scalable's own command line (https://github.com/ScalableCapital/scalable-cli),
which holds the login. ``sc broker overview --json`` answers with the valuation and, for each
timeframe, the absolute return in euros; it reports no percentage. Every entry is one fresh
answer, so the stream is the record of the portfolio over time.

Nothing here can sign in. ``sc login`` is a device-code flow somebody completes in a browser,
and the session it creates ends seven days later at the latest, or after 24 hours in which
nothing was asked. Asking every few minutes rules out the second; the first comes round every
week, and the payload then says ``login_required`` until somebody has run ``sc login`` again.

A failure that mends itself -- no network, a rate limit, a timeout -- publishes nothing and
leaves the last reading standing: the age of the newest entry says how old the figure is, and
the record holds no outages dressed up as readings. A failure somebody has to mend is
published, with the reason.

Only ``broker overview`` is ever run, and it only reads. Only figures are published: the
account and portfolio ids ``sc`` answers with stay in this module.
"""

import datetime
import json
import logging
import math
import os
import re
import shutil
import subprocess
import time
from typing import Any

import redis

import subprocess_safe
from jobs import publish

logger = logging.getLogger(__name__)

#: ``--include-year-to-date`` adds the year-to-date return to the timeframes.
COMMAND = ("broker", "overview", "--include-year-to-date", "--json")
#: One answer is up to three requests: a token refresh, the portfolio lookup, the overview.
TIMEOUT = 30
#: How long to leave ``sc`` alone after a rate limit that does not say how long. Scalable
#: publishes no thresholds.
BACK_OFF = datetime.timedelta(minutes=15)

#: The payload's ``reason`` for each error code ``sc`` reports, and for the two failures it
#: never gets to report (``not_installed``, ``timed_out``). A code not listed here is
#: ``error``: the codes are ``sc``'s to change, and the reasons are this stream's contract.
REASONS = {
    "not_installed": "not_installed",
    "no_session": "login_required",
    "refresh_relogin_required": "login_required",
    "secret_storage_unavailable": "keyring_unavailable",
    "broker_context_missing": "no_portfolio_selected",
    "broker_response_invalid": "bad_response",
    "rate_limited": "rate_limited",
    "timed_out": "unreachable",
    "network_error": "unreachable",
    "backend_http_error": "unreachable",
    "refresh_retryable": "unreachable",
    "session_changed": "unreachable",
}
#: The reasons that pass without anybody doing anything, and are therefore not published.
SELF_MENDING = frozenset({"unreachable", "rate_limited"})

_RETRY_AFTER = re.compile(r"retry after (\d+)s")


def executable() -> str | None:
    """The ``sc`` to run: ``BACKEND_SCALABLE_CLI`` if set, else the one on ``PATH``."""
    return os.environ.get("BACKEND_SCALABLE_CLI") or shutil.which("sc")


def _failure(code: str) -> dict[str, Any]:
    """An envelope in ``sc``'s shape, for a failure ``sc`` never got to report."""
    return {"ok": False, "error": {"code": code}}


def ask() -> Any:
    """What ``sc`` answered, parsed; ``None`` where the answer is not JSON."""
    path = executable()
    if path is None:
        return _failure("not_installed")
    try:
        result = subprocess_safe.run([path, *COMMAND], timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return _failure("timed_out")
    except OSError:
        return _failure("not_installed")
    # sc prints its envelope on failure too and says so in it, so the exit code adds nothing.
    try:
        return json.loads(result.stdout)
    except ValueError:
        return None


def number(value: object) -> float | None:
    """``value`` as a float. ``sc`` passes amounts on as numbers or as decimal strings."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        amount = float(value)
    except ValueError:
        return None
    return amount if math.isfinite(amount) else None


def _unavailable(reason: str) -> dict[str, Any]:
    return {"available": False, "reason": reason}


def build_measurement(envelope: Any) -> dict[str, Any]:
    """The ``portfolio`` payload for ``envelope``, what ``sc broker overview --json`` printed."""
    if not isinstance(envelope, dict):
        return _unavailable("bad_response")
    if envelope.get("ok") is not True:
        error = envelope.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        return _unavailable(REASONS.get(code, "error") if isinstance(code, str) else "bad_response")

    data = envelope.get("data")
    result = data.get("result") if isinstance(data, dict) else None
    valuation = result.get("valuation") if isinstance(result, dict) else None
    if not isinstance(result, dict) or not isinstance(valuation, dict):
        return _unavailable("bad_response")
    total = number(valuation.get("total"))
    if total is None:
        return _unavailable("bad_response")

    timestamps = result.get("timestamps")
    valued_at = timestamps.get("valuation_timestamp_utc") if isinstance(timestamps, dict) else None
    performance = result.get("performance")
    returns = {
        item["timeframe"].lower(): number(item.get("simpleAbsoluteReturn"))
        for item in (performance if isinstance(performance, list) else [])
        if isinstance(item, dict) and isinstance(item.get("timeframe"), str)
    }
    return {
        "available": True,
        "total": total,
        "securities": number(valuation.get("securities")),
        "crypto": number(valuation.get("crypto")),
        "valued_at": valued_at if isinstance(valued_at, str) else None,
        "returns": returns,
    }


def _error(envelope: Any) -> tuple[str, str]:
    """``(code, message)`` as ``sc`` reported them; empty strings where it reported none."""
    error = envelope.get("error") if isinstance(envelope, dict) else None
    if not isinstance(error, dict):
        return "", ""
    return str(error.get("code") or ""), str(error.get("message") or "")


def retry_after(envelope: Any) -> datetime.timedelta:
    """How long a rate-limited ``envelope`` asks to be left alone; ``BACK_OFF`` if it is silent."""
    match = _RETRY_AFTER.search(_error(envelope)[1])
    return datetime.timedelta(seconds=int(match.group(1))) if match else BACK_OFF


class Sampler:
    """Asks ``sc``, leaves it alone while it is rate-limited, and decides what is published."""

    def __init__(self, ask: Any = ask, clock: Any = time.monotonic) -> None:
        self.ask = ask
        self.clock = clock
        self.next_attempt = 0.0
        #: The reason of the last answer, so a failure is logged when it starts, not per tick.
        self.last_reason: str | None = None

    def sample(self) -> dict[str, Any] | None:
        """The measurement to publish, or ``None`` when there is nothing to say."""
        if self.clock() < self.next_attempt:
            return None
        envelope = self.ask()
        measurement = build_measurement(envelope)
        reason = measurement.get("reason")
        if reason == "rate_limited":
            self.next_attempt = self.clock() + retry_after(envelope).total_seconds()
        if reason != self.last_reason:
            self._log(reason, envelope)
            self.last_reason = reason
        return None if reason in SELF_MENDING else measurement

    def _log(self, reason: str | None, envelope: Any) -> None:
        if reason is None:
            if self.last_reason is not None:
                logger.info("portfolio: reading again")
            return
        level = logging.INFO if reason in SELF_MENDING else logging.WARNING
        code, message = _error(envelope)
        # sc's own words where it had any: they name the command that mends the failure.
        logger.log(level, "portfolio: %s%s", reason, f" (sc: {code}: {message})" if message else "")


_sampler = Sampler()


def run(r: redis.Redis) -> None:
    measurement = _sampler.sample()
    if measurement is not None:
        publish(r, "portfolio", measurement)
