"""Put a past into a stream that is already being written: what the backfill scripts share.

A stream takes entries in the order of their ids and no other, so older ones cannot be added
to one that exists: the stream is deleted and written again, the past in its place among
every entry it held, each of those with the id and the fields it had. That happens in one
transaction, which starts over if the service writes an entry in the meantime, so no reader
sees a stream without its newest entry and nothing the service wrote is lost.

An entry put in this way says so, with ``backfilled: true`` in its measurement: it is a later
account of that moment and not one written at it. That key is also how a second run finds
the entries of the first, to replace them.
"""

import json
import math
import os
from typing import Any, cast

import redis
import redis.client

#: A stream's entry as redis-py hands it over, and as it is written back: id and fields.
Entry = tuple[bytes, dict[bytes, bytes]]


def _measurement(fields: dict[bytes, bytes]) -> dict[str, Any] | None:
    try:
        measurement = json.loads(fields[b"measurement"])
    except (KeyError, ValueError):
        return None
    return measurement if isinstance(measurement, dict) else None


def is_backfilled(fields: dict[bytes, bytes]) -> bool:
    """Whether an entry was put into the stream afterwards, and not written by the service."""
    measurement = _measurement(fields)
    return measurement is not None and measurement.get("backfilled") is True


def _is_reading(fields: dict[bytes, bytes]) -> bool:
    """Whether an entry holds a measurement, and not the reason there is none."""
    measurement = _measurement(fields)
    return measurement is not None and measurement.get("available") is True


def _order(entry_id: bytes) -> tuple[int, int]:
    """An entry id as Redis orders it: its millisecond, then its number within that."""
    milliseconds, _, sequence = entry_id.partition(b"-")
    return int(milliseconds), int(sequence or 0)


def rebuilt(existing: list[Entry], past: dict[int, dict[str, Any]]) -> list[Entry]:
    """The stream as it is to be: ``past`` among everything the service wrote, untouched.

    ``past`` is the measurement for each millisecond to put in. Entries put in earlier are
    dropped, so that running a backfill again replaces them. Only the time before the
    service's first reading is filled: from there on the stream holds what was answered at
    the time, and a later account of the same hours must not be laid over it. An entry of
    the service from before that reading -- the reason there was none yet -- stays where it
    is, with the past around it.
    """
    recorded = [entry for entry in existing if not is_backfilled(entry[1])]
    first_reading = next((_order(entry[0])[0] for entry in recorded if _is_reading(entry[1])), math.inf)
    taken = {entry[0] for entry in recorded}
    added: list[Entry] = [
        (entry_id, {b"measurement": json.dumps(past[written]).encode()})
        for written in sorted(past)
        if written < first_reading and (entry_id := f"{written}-0".encode()) not in taken
    ]
    return sorted(added + recorded, key=lambda entry: _order(entry[0]))


def rebuild(
    r: redis.Redis, stream: str, past: dict[int, dict[str, Any]], *, dry_run: bool = False
) -> tuple[int, int, int]:
    """Write ``stream`` again with ``past`` in it; returns how many entries were kept, put
    in and taken out.

    One transaction. It watches the stream, and starts over from reading it if the service
    writes an entry before the transaction runs.
    """
    counts = (0, 0, 0)

    def write(pipe: redis.client.Pipeline) -> None:
        nonlocal counts
        # Bytes, because no client here is made with decode_responses.
        existing = cast("list[Entry]", pipe.xrange(stream))
        entries = rebuilt(existing, past)
        kept = sum(1 for entry in existing if not is_backfilled(entry[1]))
        counts = (kept, len(entries) - kept, len(existing) - kept)
        if dry_run:
            return
        pipe.multi()
        pipe.delete(stream)
        for entry_id, fields in entries:
            # No cap here: the service trims at its next write, to the cap it is configured with.
            pipe.xadd(stream, cast("dict[Any, Any]", fields), id=entry_id)

    r.transaction(write, stream)
    return counts


def connect() -> redis.Redis:
    """Redis as the service reaches it, with time to hand over a stream of months."""
    return redis.Redis(
        host=os.environ.get("BACKEND_REDIS_HOST", "localhost"),
        port=int(os.environ.get("BACKEND_REDIS_PORT", "6379")),
        db=int(os.environ.get("BACKEND_REDIS_DB", "1")),
        socket_timeout=60,
        socket_connect_timeout=2,
    )


def report(counts: tuple[int, int, int], *, dry_run: bool) -> str:
    """One line saying what a rebuild did, or would do."""
    kept, added, removed = counts
    would = "would be " if dry_run else ""
    return f"{kept} entries of the service {would}kept, {removed} backfilled {would}taken out, {added} {would}put in"
