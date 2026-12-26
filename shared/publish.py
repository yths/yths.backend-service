"""The Redis connection and the one write every job performs.

A published measurement always has the same shape: one ``XADD`` into one stream, carrying a
single ``measurement`` field whose value is a JSON object, into a stream capped by
``MAXLEN ~`` so the database cannot grow without bound. Consumers read it back through the
mirror image of this function, and nothing else in the contract varies.

Owning both halves here is what lets a stream be renamed, or a cap changed, in one place.
The connection settings live here for the same reason: the service, the pacman hook and the
debug tool are three processes that must reach the same database, and each carried its own
copy of the three environment variables before this module existed.
"""

import json
import os
from typing import Any

import redis

#: Roughly 24 h of 1 Hz data at the ~50 bytes a typical measurement occupies. A job whose
#: payload is larger declares its own ``MAXLEN`` rather than changing this one.
DEFAULT_MAXLEN = 86400

#: Read by every process that talks to the database, including the qtile widgets on the
#: consuming side, which is why the names are not namespaced per component.
HOST = os.environ.get("BACKEND_REDIS_HOST", "localhost")
PORT = int(os.environ.get("BACKEND_REDIS_PORT", "6379"))
DB = int(os.environ.get("BACKEND_REDIS_DB", "1"))


def connect(**overrides: Any) -> redis.Redis:
    """A client for the configured database. Does not connect; the first call does that.

    The timeouts are the point. A default client blocks forever on an unreachable server,
    and a job that blocks forever holds its lock forever, so one wedged connection would
    silently stop that stream for the rest of the session. A timed-out command is retried by
    the client itself, which is why nothing here asks for that.
    """
    settings: dict[str, Any] = {
        "host": HOST,
        "port": PORT,
        "db": DB,
        "socket_timeout": 5,
        "socket_connect_timeout": 2,
    }
    settings.update(overrides)
    return redis.Redis(**settings)


def publish(
    r: redis.Redis, stream: str, measurement: dict[str, Any], maxlen: int = DEFAULT_MAXLEN
) -> None:
    """Append ``measurement`` to ``stream`` as JSON, trimming the stream to ``maxlen``.

    ``approximate=True`` lets Redis trim on whole macro-nodes, which is what makes the cap
    cost nothing per write. The stream therefore holds *about* ``maxlen`` entries, never
    fewer.
    """
    r.xadd(
        stream,
        {"measurement": json.dumps(measurement)},
        maxlen=maxlen,
        approximate=True,
    )
