"""Claude plan usage: asked of the endpoint Claude Code asks, and read from its cache.

Claude Code fetches the account's usage limits -- the five-hour session window, the weekly
windows, extra-usage credits -- from ``GET /api/oauth/usage`` and stores the last response in
its global config, ``~/.claude.json``, under ``cachedUsageUtilization``. It only does so when
its usage view is opened, so the cache alone can be hours old.

This job therefore asks the endpoint itself, at most every ``FETCH_EVERY``, with the access
token Claude Code keeps in ``~/.claude/.credentials.json``, and publishes whichever of that
answer and Claude Code's cache is newer. The endpoint is undocumented, so any answer it does
not like is treated as an outage of the live source, not of the widget: the cache stands in.
The one exception is a token the endpoint refuses. While the credentials file still holds
that token and no reading is current, the payload is ``token_rejected`` in place of figures
that only grow older: nothing here can mend it, and somebody has to sign in again.

The token is only ever read. Refreshing it would rotate the refresh token Claude Code holds
and sign it out, so an expired token simply waits for Claude Code to refresh it, and a
rejected one is not sent again until the credentials file holds a different one. Nothing is
written to Claude Code's files.

Only usage figures are published. The cache sits beside the account's name, e-mail and
organisation, and none of that -- nor the token -- leaves this module.
"""

import datetime
import hashlib
import json
import logging
import os
import threading
import time
from typing import Any

import redis
import requests

from jobs import publish

logger = logging.getLogger(__name__)

#: Older than this, a reading is published but flagged ``stale``: the live source has been
#: failing for a while, and Claude Code has not fetched since either.
STALE_AFTER = datetime.timedelta(minutes=15)

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
#: The header Claude Code sends to have an OAuth token accepted by the API.
OAUTH_BETA = "oauth-2025-04-20"
#: How often the endpoint is asked. The job itself runs more often so countdowns stay current.
FETCH_EVERY = datetime.timedelta(minutes=5)
#: How long to leave the endpoint alone after it rate-limits or fails without saying how long.
BACK_OFF = datetime.timedelta(minutes=15)
#: A token this close to expiry is left for Claude Code to refresh rather than sent.
EXPIRY_MARGIN = datetime.timedelta(minutes=1)
REQUEST_TIMEOUT = 10

#: The windows the payload carries alongside ``limits``, as Claude Code names them.
WINDOWS = ("five_hour", "seven_day")


def config_path() -> str:
    """Where Claude Code keeps its global config, honouring ``CLAUDE_CONFIG_DIR``."""
    directory = os.environ.get("CLAUDE_CONFIG_DIR")
    if directory:
        return os.path.join(os.path.expanduser(directory), ".claude.json")
    return os.path.expanduser("~/.claude.json")


def credentials_path() -> str:
    """Where Claude Code keeps its OAuth credentials, honouring ``CLAUDE_CONFIG_DIR``."""
    directory = os.environ.get("CLAUDE_CONFIG_DIR")
    base = os.path.expanduser(directory) if directory else os.path.expanduser("~/.claude")
    return os.path.join(base, ".credentials.json")


def read_token(path: str | None = None, now_ms: float | None = None) -> str | None:
    """The stored access token, or ``None`` when there is none or it is (about to be) expired.

    An expired token is not refreshed here: see the module docstring.
    """
    try:
        with open(path or credentials_path(), encoding="utf-8") as handle:
            oauth = json.load(handle).get("claudeAiOauth")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(oauth, dict):
        return None
    token, expires_ms = oauth.get("accessToken"), oauth.get("expiresAt")
    if not isinstance(token, str) or not token:
        return None
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    margin_ms = EXPIRY_MARGIN.total_seconds() * 1000
    if isinstance(expires_ms, (int, float)) and expires_ms - margin_ms <= now_ms:
        return None
    return token


def _fingerprint(token: str) -> str:
    """Enough to recognise a token again without keeping it."""
    return hashlib.sha256(token.encode()).hexdigest()


def _retry_after(response: requests.Response) -> datetime.timedelta:
    try:
        return datetime.timedelta(seconds=max(0, int(response.headers.get("Retry-After", ""))))
    except ValueError:
        return BACK_OFF


class LiveUsage:
    """Asks the usage endpoint, no more often than it should be asked.

    ``latest`` is the newest answer in the shape of Claude Code's cache entry, so it goes
    through ``build_measurement`` the same way.
    """

    def __init__(self, get: Any = requests.get, clock: Any = time.monotonic) -> None:
        self.get = get
        self.clock = clock
        self.latest: dict[str, Any] | None = None
        self.next_attempt = 0.0
        self.rejected: str | None = None
        self.lock = threading.Lock()

    def _wait(self, delay: datetime.timedelta) -> None:
        self.next_attempt = self.clock() + delay.total_seconds()

    def refuses(self, token: str | None) -> bool:
        """Whether the endpoint refused ``token``, the one the credentials file holds now.

        A token that has expired is ``None`` and is not refused: Claude Code replaces it the
        next time it runs, with nobody signing in.
        """
        with self.lock:
            return token is not None and self.rejected == _fingerprint(token)

    def refresh(self, token: str | None, account: str | None) -> None:
        """Ask the endpoint if it is due and ``token`` is usable; failures only log."""
        with self.lock:
            if token is None or self.clock() < self.next_attempt:
                return
            if self.rejected == _fingerprint(token):
                return
            try:
                response = self.get(
                    USAGE_URL,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "anthropic-beta": OAUTH_BETA,
                        "User-Agent": "yths.backend-service",
                    },
                    timeout=REQUEST_TIMEOUT,
                )
            except requests.RequestException as error:
                logger.info("claude_usage: the usage endpoint is unreachable: %s", type(error).__name__)
                self._wait(BACK_OFF)
                return
            if response.status_code in (401, 403):
                # Not retried with the same token: Claude Code will put a fresh one in place.
                logger.warning("claude_usage: the usage endpoint refused the token (%s)", response.status_code)
                self.rejected = _fingerprint(token)
                return
            if response.status_code == 429:
                delay = _retry_after(response)
                logger.info("claude_usage: rate-limited, asking again in %s", delay)
                self._wait(delay)
                return
            try:
                utilization = response.json() if response.ok else None
            except ValueError:
                utilization = None
            if not isinstance(utilization, dict):
                logger.warning("claude_usage: the usage endpoint answered %s without usage", response.status_code)
                self._wait(BACK_OFF)
                return
            self.latest = {
                "fetchedAtMs": int(time.time() * 1000),
                "accountUuid": account,
                "utilization": utilization,
            }
            self.rejected = None
            self._wait(FETCH_EVERY)


def newest_cache(config: Any, live: dict[str, Any] | None) -> Any:
    """``config`` with ``cachedUsageUtilization`` replaced by ``live`` when that is newer.

    A live answer stands in even where Claude Code has never cached one.
    """
    if live is None:
        return config
    cached = config.get("cachedUsageUtilization") if isinstance(config, dict) else None
    cached_ms = cached.get("fetchedAtMs") if isinstance(cached, dict) else None
    if isinstance(cached_ms, (int, float)) and cached_ms > live["fetchedAtMs"]:
        return config
    return {**(config if isinstance(config, dict) else {}), "cachedUsageUtilization": live}


def read_config(path: str | None = None) -> Any:
    """The parsed config file, or ``None`` when it is absent.

    Raises ``ValueError`` when the file is not valid JSON -- including while Claude Code is
    halfway through rewriting it -- so the caller can skip a tick instead of publishing an
    outage that is really a torn read.
    """
    try:
        with open(path or config_path(), encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return None


def _parse_time(value: object) -> datetime.datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.UTC)


def _with_countdown(entry: dict[str, Any], now: datetime.datetime) -> dict[str, Any]:
    """``entry`` plus ``resets_in``, seconds until ``resets_at`` (negative once passed)."""
    entry = dict(entry)
    moment = _parse_time(entry.get("resets_at"))
    entry["resets_in"] = None if moment is None else int((moment - now).total_seconds())
    return entry


def _unavailable(reason: str) -> dict[str, Any]:
    return {"available": False, "reason": reason}


def build_measurement(config: Any, now: datetime.datetime | None = None) -> dict[str, Any]:
    """The ``claude_usage`` payload for ``config``, Claude Code's parsed config file."""
    now = now or datetime.datetime.now(datetime.UTC)
    if not isinstance(config, dict):
        return _unavailable("no_config")
    cache = config.get("cachedUsageUtilization")
    if not isinstance(cache, dict):
        return _unavailable("no_cache")
    utilization = cache.get("utilization")
    fetched_ms = cache.get("fetchedAtMs")
    if not isinstance(utilization, dict) or not isinstance(fetched_ms, (int, float)):
        return _unavailable("bad_response")

    # The cache is per login. After switching accounts it still holds the old account's
    # figures until Claude Code fetches again, and those are not this account's limits.
    account = (config.get("oauthAccount") or {}).get("accountUuid")
    if account and cache.get("accountUuid") and cache["accountUuid"] != account:
        return _unavailable("other_account")

    fetched_at = datetime.datetime.fromtimestamp(fetched_ms / 1000, datetime.UTC)
    age = now - fetched_at

    limits = [
        _with_countdown(limit, now)
        for limit in utilization.get("limits") or []
        if isinstance(limit, dict)
    ]
    measurement = {
        "available": True,
        "fetched_at": fetched_at.isoformat(),
        "age": int(age.total_seconds()),
        "limits": limits,
        "extra_usage": utilization.get("extra_usage") if isinstance(utilization.get("extra_usage"), dict) else None,
    }
    for window in WINDOWS:
        value = utilization.get(window)
        measurement[window] = _with_countdown(value, now) if isinstance(value, dict) else None

    # A window whose reset has passed was refilled since the cache was written, so its
    # figure overstates the usage now -- the same untrustworthiness as an old fetch.
    reset_passed = any(
        entry.get("resets_in") is not None and entry["resets_in"] < 0
        for entry in [*limits, *(measurement[w] for w in WINDOWS if measurement[w])]
    )
    measurement["stale"] = age > STALE_AFTER or reset_passed
    return measurement


_live = LiveUsage()


def run(r: redis.Redis) -> None:
    # Claude Code rewrites ~/.claude.json while it runs, so an unparseable file is usually a
    # torn read rather than an outage: skip the tick and let the previous entry stand.
    try:
        config = read_config()
    except (OSError, ValueError) as error:
        logger.warning("claude_usage: could not read the Claude Code config, skipping: %s", error)
        return
    account = (config.get("oauthAccount") or {}).get("accountUuid") if isinstance(config, dict) else None
    token = read_token()
    _live.refresh(token, account)
    measurement = build_measurement(newest_cache(config, _live.latest))
    # A current reading is shown whoever fetched it. Without one, a refused token is the
    # reason there is none, and the only reason a client can tell somebody to act on.
    if _live.refuses(token) and not (measurement["available"] and not measurement["stale"]):
        measurement = _unavailable("token_rejected")
    publish(r, "claude_usage", measurement)
