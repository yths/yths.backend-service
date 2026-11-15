"""The jobs ``monitor.py`` schedules, one module per Redis stream.

Each module is named after the stream it writes and exposes ``run``, which takes the Redis
client (and whatever else the job needs) and appends one entry. ``publish`` is the only way
an entry is written, so every stream has the same shape: a single ``measurement`` field
holding a JSON object, capped at ``STREAM_MAXLEN`` entries.
"""

import json
from typing import Any

import redis

#: Roughly 24 h of 1 Hz data, so Redis memory stays bounded. ``pacman_post_transaction.py``
#: carries its own copy: it is installed to /usr/local/bin without this package.
STREAM_MAXLEN = 86400


def publish(r: redis.Redis, stream: str, measurement: dict[str, Any]) -> None:
    """Append ``measurement`` to ``stream`` as the entry's single ``measurement`` field."""
    r.xadd(
        stream,
        {"measurement": json.dumps(measurement)},
        maxlen=STREAM_MAXLEN,
        approximate=True,
    )
