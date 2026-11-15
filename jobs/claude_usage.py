"""Claude plan usage, read from the cache Claude Code keeps on disk.

Claude Code fetches the account's usage limits itself -- the five-hour session window, the
weekly windows, extra-usage credits -- and stores the last response in its global config
file, ``~/.claude.json``, under ``cachedUsageUtilization``. This reads that cache rather
than calling the endpoint Claude Code calls: the endpoint is undocumented, and reaching it
would mean a second process holding the account's OAuth token. The cost is freshness. The
cache is only as new as Claude Code's last fetch, so every measurement says how old it is,
and ``stale`` marks one a client should not present as current.

Only usage figures are published. The cache sits beside the account's name, e-mail and
organisation, and none of that leaves this module.
"""

import datetime
import json
import logging
import os
from typing import Any

import redis

from jobs import publish

logger = logging.getLogger(__name__)

#: Older than this, a reading is published but flagged ``stale``. Claude Code refreshes the
#: cache while it runs, so a gap this long means no session has been open to refresh it.
STALE_AFTER = datetime.timedelta(minutes=15)

#: The windows the payload carries alongside ``limits``, as Claude Code names them.
WINDOWS = ("five_hour", "seven_day")


def config_path() -> str:
    """Where Claude Code keeps its global config, honouring ``CLAUDE_CONFIG_DIR``."""
    directory = os.environ.get("CLAUDE_CONFIG_DIR")
    if directory:
        return os.path.join(os.path.expanduser(directory), ".claude.json")
    return os.path.expanduser("~/.claude.json")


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


def run(r: redis.Redis) -> None:
    # Claude Code rewrites ~/.claude.json while it runs, so an unparseable file is usually a
    # torn read rather than an outage: skip the tick and let the previous entry stand.
    try:
        config = read_config()
    except (OSError, ValueError) as error:
        logger.warning("claude_usage: could not read the Claude Code config, skipping: %s", error)
        return
    publish(r, "claude_usage", build_measurement(config))
