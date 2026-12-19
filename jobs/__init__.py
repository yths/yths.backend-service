"""The jobs ``monitor.py`` schedules, one module per Redis stream.

Each module is named after the stream it writes and exposes ``run``, which takes the Redis
client (and whatever else the job needs) and appends one entry. ``publish`` is the only way
an entry is written, so every stream has the same shape: a single ``measurement`` field
holding a JSON object, capped at ``maxlen`` entries of that stream.
"""

import functools
import json
import logging
import os
import threading
from typing import Any

import redis
import redis.exceptions

logger = logging.getLogger(__name__)

#: Roughly 24 h of 1 Hz data, so Redis memory stays bounded.
STREAM_MAXLEN = 86400

#: The streams the default is wrong for. ``health`` is written every ten seconds and only its
#: newest entry is ever of use, so it keeps a day and not ten.
MAXLEN = {"health": 8640}

#: Redis cannot be talked to: gone, restarting, or not answering in time.
UNREACHABLE = (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError)


def _configured(variable: str) -> int | None:
    """The stream cap ``variable`` sets in the environment; ``None`` when it sets none."""
    value = os.environ.get(variable)
    if value is None or not value.strip():
        return None
    try:
        entries = int(value)
    except ValueError:
        entries = 0
    if entries < 1:
        logger.warning("%s=%s is not a number of entries, ignoring it", variable, value)
        return None
    return entries


@functools.cache
def maxlen(stream: str) -> int:
    """How many entries ``stream`` keeps.

    ``BACKEND_STREAM_MAXLEN_<STREAM>`` sets it for one stream and ``BACKEND_STREAM_MAXLEN``
    for all of them; without either it is ``MAXLEN`` or ``STREAM_MAXLEN``. Like the rest of
    the configuration it is read once, so a change takes a restart.
    """
    for variable in (f"BACKEND_STREAM_MAXLEN_{stream.upper()}", "BACKEND_STREAM_MAXLEN"):
        entries = _configured(variable)
        if entries is not None:
            return entries
    return MAXLEN.get(stream, STREAM_MAXLEN)


class _Connection:
    """Whether Redis was reachable at the last write, so that losing it is said once.

    Every job writes on its own thread and several write each second: without this an
    outage is the same failure reported by each of them, for as long as it lasts.
    """

    def __init__(self) -> None:
        self.lost = False
        self.lock = threading.Lock()

    def failed(self, error: Exception) -> None:
        with self.lock:
            first, self.lost = not self.lost, True
        if first:
            logger.warning("lost Redis, measurements are dropped until it is back: %s", error)

    def succeeded(self) -> None:
        if not self.lost:
            return
        with self.lock:
            was_lost, self.lost = self.lost, False
        if was_lost:
            logger.info("Redis is back, publishing again")


_connection = _Connection()


def publish(r: redis.Redis, stream: str, measurement: dict[str, Any]) -> None:
    """Append ``measurement`` to ``stream`` as the entry's single ``measurement`` field.

    A measurement that cannot be delivered is dropped: the next tick takes a newer one, and
    nothing a job could do about an unreachable Redis is better than carrying on.
    """
    try:
        r.xadd(
            stream,
            {"measurement": json.dumps(measurement)},
            maxlen=maxlen(stream),
            approximate=True,
        )
    except UNREACHABLE as error:
        _connection.failed(error)
        return
    _connection.succeeded()
