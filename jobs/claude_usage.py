"""Publish how much of the Claude subscription's session and weekly budgets is spent.

Claude Code keeps utilization in memory only: nothing on disk carries the percentages, the
transcripts under ``~/.claude/projects`` record token counts but not the rate-limit response
headers, and there is no non-interactive CLI command. The only authoritative source is the
endpoint the ``/usage`` view reads, so this job is the one that makes a request on the
user's behalf rather than reading the machine.

The OAuth access token is borrowed read-only from Claude Code's credential file. This job
never refreshes it -- refresh tokens rotate, so renewing one here would invalidate the CLI's
copy and log the user out. An expired token is reported as such; Claude Code renews it on
its next run.

The endpoint is internal and undocumented, so nothing here is keyed on a fixed schema:
unknown fields pass through verbatim and the only transformation is a ``resets_in``
countdown alongside every ``resets_at``.
"""

import datetime
import json
import logging
import os
import time
from typing import Any

import requests
import schedule

import shared.publish

logger = logging.getLogger(__name__)

STREAM = "claude_usage"

#: The endpoint serves one request per two minutes and answers the rest with 429. Measured,
#: not documented: at the 30 s this job used to poll at, three of every four requests were
#: refused for three weeks, and the readings still only ever changed every two minutes. A
#: slower cadence therefore costs no freshness -- it just stops asking for what was never
#: going to be answered. The backoff below is what keeps this number from having to be right.
INTERVAL = 120

#: Two missed polls is enough to stop calling a cached reading current. It has to be derived
#: from the cadence: at 30 s this was 60, which is shorter than the two minutes the endpoint
#: actually refreshes in, so every healthy reading was flagged stale for half of each cycle.
STALE_AFTER = INTERVAL * 2

#: The same ~24 h window every other stream keeps. Derived, because this stream publishes the
#: endpoint's whole payload -- ~2 KB against the ~50 bytes of a `bluetooth` entry -- so the
#: number of entries a day is worth is the part that changes when the cadence does.
MAXLEN = shared.publish.DEFAULT_MAXLEN // INTERVAL

PAYLOAD = (
    "`available: bool`, `stale: bool`, `age: int` (s since the last successful poll), "
    "`reason: str?` (only when the last poll failed), plus the endpoint's payload verbatim "
    "— `five_hour`, `seven_day`, `limits[]`, … Every object with a `resets_at` also gets "
    "`resets_in: int?` seconds."
)

#: Longest a rejection may silence this job. Half an hour, because the reading is a slow
#: number and a consumer showing a 30-minute-old utilization greyed out is better served than
#: by a job that keeps asking.
MAX_BACKOFF = 1800

USAGE_URL = os.environ.get(
    "BACKEND_CLAUDE_USAGE_URL", "https://api.anthropic.com/api/oauth/usage"
)
CREDENTIALS_PATH = os.path.expanduser(
    os.environ.get("BACKEND_CLAUDE_CREDENTIALS", "~/.claude/.credentials.json")
)

#: The last payload that arrived, re-published with a staleness flag whenever a poll fails,
#: so a consumer greys out a reading it can no longer trust instead of rendering 90 % as 0 %.
_cache: dict[str, Any] = {}

#: How long the endpoint's last rejection is being respected for, and the monotonic time it
#: expires at. A dict for the same reason `_cache` is one: this is state the process carries
#: between ticks, and mutating it needs no `global`.
_throttle: dict[str, float] = {"seconds": 0.0, "until": 0.0}


def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    return scheduler.every(INTERVAL).seconds


def read_access_token(path: str | None = None) -> tuple[str | None, float | None]:
    """Return ``(access_token, expires_at_ms)`` from Claude Code's credential file.

    Returns ``(None, None)`` if the file is missing, unreadable, or carries no token, so a
    host without Claude Code degrades to "unavailable" instead of raising. ``expires_at_ms``
    is ``None`` when the file omits it.
    """
    try:
        with open(path or CREDENTIALS_PATH) as input_handle:
            oauth = json.load(input_handle).get("claudeAiOauth")
    except (OSError, ValueError):
        return None, None
    if not isinstance(oauth, dict) or not oauth.get("accessToken"):
        return None, None
    return oauth["accessToken"], oauth.get("expiresAt")


def is_expired(expires_at_ms: float | None, now: float | None = None) -> bool:
    """Whether the access token is past its expiry.

    An absent expiry is treated as valid -- better to attempt the call and let the endpoint
    decide than to suppress it on a missing field.
    """
    if not isinstance(expires_at_ms, int | float) or isinstance(expires_at_ms, bool):
        return False
    return expires_at_ms / 1000 <= (time.time() if now is None else now)


def fetch(token: str, url: str | None = None, timeout: int = 5) -> Any:
    """GET the usage endpoint and return the decoded payload.

    Raises ``requests.RequestException`` on transport or HTTP errors, and ``ValueError`` if
    the body is not JSON.
    """
    response = requests.get(
        url or USAGE_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()


def _seconds_until(value: Any, now: float) -> int | None:
    """Seconds from ``now`` until the ISO-8601 ``value``, clamped at 0.

    Returns ``None`` if the value is absent or unparseable.
    """
    if not isinstance(value, str):
        return None
    try:
        target = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    if target.tzinfo is None:
        target = target.replace(tzinfo=datetime.UTC)
    return max(0, int(target.timestamp() - now))


def _with_countdown(value: Any, now: float) -> Any:
    """Recursively copy ``value``, adding ``resets_in`` beside every ``resets_at``.

    Applied to the whole payload rather than to named windows, so limit objects nested in
    ``limits[]`` -- and any window the endpoint grows later -- get a countdown without this
    module knowing their names.
    """
    if isinstance(value, dict):
        result = {key: _with_countdown(item, now) for key, item in value.items()}
        if "resets_at" in result:
            result["resets_in"] = _seconds_until(value.get("resets_at"), now)
        return result
    if isinstance(value, list):
        return [_with_countdown(item, now) for item in value]
    return value


def stamp(
    payload: Any, fetched_at: float, stale_after: float, now: float | None = None
) -> dict[str, Any]:
    """Build the published measurement from a fetched payload.

    ``utilization`` is already a 0-100 percent as the endpoint returns it -- the same number
    ``limits[].percent`` and the website show -- so it is passed through untouched.

    Countdowns are recomputed here rather than at fetch time because ``resets_at`` is
    absolute wall-clock: a cached payload's utilization goes stale, but its reset time stays
    correct and should keep ticking down.
    """
    now = time.time() if now is None else now
    age = max(0, int(now - fetched_at))
    measurement: dict[str, Any] = {"available": True, "stale": age > stale_after, "age": age}
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key not in measurement:
                measurement[key] = _with_countdown(value, now)
    return measurement


def _backoff_seconds(response: requests.Response | None) -> float:
    """How long to stop asking after a rejection, doubling while rejections continue.

    ``Retry-After`` is honoured when it names a positive number of seconds. This endpoint
    sends ``Retry-After: 0`` alongside its 429, which read literally means "retry
    immediately" from a server that is refusing to answer -- so a non-positive value is
    treated as absent, and the doubling delay is used instead.
    """
    header = response.headers.get("Retry-After") if response is not None else None
    try:
        stated = float(header)
    except (TypeError, ValueError):
        stated = 0.0
    if stated > 0:
        return min(stated, MAX_BACKOFF)
    return min(max(INTERVAL, _throttle["seconds"] * 2), MAX_BACKOFF)


def _throttled(now: float | None = None) -> bool:
    """Whether the last rejection is still being respected."""
    return (time.monotonic() if now is None else now) < _throttle["until"]


def _poll() -> str | None:
    """Refresh the cache from the endpoint; return a failure reason, or ``None`` on success.

    The credential file is re-read every poll rather than cached, so a token refresh written
    by Claude Code is picked up on the next tick.
    """
    if _throttled():
        # No request at all. A 429 is the endpoint saying the answer will not be different
        # yet, and asking anyway is how three of every four requests came to be refused.
        return "rate_limited"
    token, expires_at = read_access_token()
    if token is None:
        return "no_credentials"
    if is_expired(expires_at):
        # Calling would be a guaranteed 401. Claude Code renews the token on its next run;
        # this job never does, because refresh tokens rotate and renewing one here would log
        # the CLI out.
        return "token_expired"
    try:
        payload = fetch(token)
        if not isinstance(payload, dict):
            raise ValueError("usage payload is not an object")
    except requests.exceptions.HTTPError as error:
        # Status code only: neither the token nor the body reaches the log.
        status = getattr(error.response, "status_code", "error")
        if status == 429:
            _throttle["seconds"] = _backoff_seconds(error.response)
            _throttle["until"] = time.monotonic() + _throttle["seconds"]
            logger.warning("rate limited; not asking again for %.0f s", _throttle["seconds"])
        else:
            logger.warning("usage endpoint returned %s", status)
        return f"http_{status}"
    except requests.exceptions.RequestException:
        logger.warning("usage endpoint unreachable")
        return "network_error"
    except ValueError:
        logger.warning("usage endpoint returned non-JSON")
        return "bad_response"
    # fetched_at first, so "payload present" always implies "timestamp present".
    _cache["fetched_at"] = time.time()
    _cache["payload"] = payload
    _throttle["seconds"] = 0.0
    _throttle["until"] = 0.0
    return None


def collect(credentials: dict[str, str]) -> dict[str, Any]:
    """The newest reading, or the last one flagged stale with the reason it could not be
    refreshed.

    Failure degrades to a flagged heartbeat rather than to silence, because a consumer can
    grey out a reading it knows is old -- it cannot distinguish an absent entry from a dead
    service.
    """
    reason = _poll()
    if "payload" in _cache:
        measurement = stamp(_cache["payload"], _cache["fetched_at"], STALE_AFTER)
    else:
        measurement = {"available": False, "stale": True}
    if reason is not None:
        measurement["reason"] = reason
    return measurement
