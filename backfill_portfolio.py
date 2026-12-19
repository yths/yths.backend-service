#!/usr/bin/env python3
"""Give the ``portfolio`` stream the past it was not running for, from the broker's own history.

``jobs/portfolio.py`` records the portfolio from the day the service first ran. The broker
remembers further back: ``sc broker chart --timeframe max --json`` answers with one point a
day since the portfolio was opened, each the valuation and the absolute return up to then.
This puts those days into the stream, each at the time the broker valued it, before the
oldest entry the service wrote itself.

A stream takes entries in the order of their ids and no other, so older ones cannot be
added to one that exists: the stream is deleted and written again, the past first and then
every entry it held, each with the id and the fields it had. That happens in one
transaction, which starts over if the service writes an entry in the meantime, so no reader
sees a stream without its newest entry and nothing the service wrote is lost.

An entry put here says so, with ``backfilled: true``: it is the broker's later account of
that day and not an answer given on it. Running this again replaces those entries with the
broker's current account of the same days and leaves the rest alone; ``--remove`` takes
them out.

    python3 backfill_portfolio.py --dry-run
    python3 backfill_portfolio.py
"""

import argparse
import datetime
import json
import math
import os
import subprocess
import sys
from typing import Any

import redis
import redis.client
import redis.exceptions

import subprocess_safe
from jobs import portfolio

STREAM = "portfolio"

#: The whole history, a point a day. The shorter timeframes are finer and reach less far.
COMMAND = ("broker", "chart", "--timeframe", "max", "--json")
#: One answer is up to three requests, as for the overview.
TIMEOUT = 30

#: A stream's entry as redis-py hands it over, and as it is written back: id and fields.
Entry = tuple[bytes, dict[bytes, bytes]]


def ask() -> Any:
    """What ``sc`` answered for the chart, parsed; ``None`` where it did not answer in JSON."""
    path = portfolio.executable()
    if path is None:
        return None
    try:
        result = subprocess_safe.run([path, *COMMAND], timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    except (subprocess.TimeoutExpired, OSError):
        return None
    try:
        return json.loads(result.stdout)
    except ValueError:
        return None


def _written(timestamp: object) -> int | None:
    """An ISO timestamp with its zone as milliseconds since the epoch, the unit of an entry id."""
    if not isinstance(timestamp, str):
        return None
    try:
        moment = datetime.datetime.fromisoformat(timestamp)
    except ValueError:
        return None
    # Without a zone it would be read as this machine's, and land on the wrong hour.
    return None if moment.tzinfo is None else int(moment.timestamp() * 1000)


def history(envelope: Any) -> dict[int, dict[str, Any]]:
    """The payload for each day in ``envelope``, by the millisecond the broker valued it at.

    ``envelope`` is what ``sc broker chart --json`` printed. A point without a valuation or
    a time is left out; an answer that is not a chart gives nothing. The payload is the
    stream's own, with what a chart does not hold left empty: only the return since the
    start is known for a past day, and not how the value was split.
    """
    data = envelope.get("data") if isinstance(envelope, dict) and envelope.get("ok") is True else None
    result = data.get("result") if isinstance(data, dict) else None
    points = result.get("data_points") if isinstance(result, dict) else None
    days: dict[int, dict[str, Any]] = {}
    for point in points if isinstance(points, list) else []:
        if not isinstance(point, dict):
            continue
        # Amounts are read as the job reads them: sc passes on a number or a decimal string.
        written, total = _written(point.get("timestamp_utc")), portfolio.number(point.get("valuation"))
        if written is None or total is None:
            continue
        days[written] = {
            "available": True,
            "total": total,
            "securities": None,
            "crypto": None,
            "valued_at": point["timestamp_utc"],
            "returns": {"max": portfolio.number(point.get("absolute_return"))},
            "backfilled": True,
        }
    return days


def is_backfilled(fields: dict[bytes, bytes]) -> bool:
    """Whether an entry was put into the stream by this script, and not written by the service."""
    try:
        measurement = json.loads(fields[b"measurement"])
    except (KeyError, ValueError):
        return False
    return isinstance(measurement, dict) and measurement.get("backfilled") is True


def _milliseconds(entry_id: bytes) -> int:
    return int(entry_id.partition(b"-")[0])


def rebuilt(existing: list[Entry], days: dict[int, dict[str, Any]]) -> list[Entry]:
    """The stream as it is to be: the past, then everything the service wrote, untouched.

    Entries this script put in earlier are dropped, so that running it again replaces them.
    Only days before the service's oldest entry are put in: from there on the stream holds
    what the broker answered at the time, and a later account of the same hours must not
    be laid over it.
    """
    recorded = [entry for entry in existing if not is_backfilled(entry[1])]
    oldest = _milliseconds(recorded[0][0]) if recorded else math.inf
    past: list[Entry] = [
        (f"{written}-0".encode(), {b"measurement": json.dumps(days[written]).encode()})
        for written in sorted(days)
        if written < oldest
    ]
    return past + recorded


def rebuild(r: redis.Redis, days: dict[int, dict[str, Any]], *, dry_run: bool = False) -> tuple[int, int, int]:
    """Write the stream again with ``days`` in it; returns how many entries were kept, put
    in and taken out.

    One transaction. It watches the stream, and starts over from reading it if the service
    writes an entry before the transaction runs.
    """
    counts = (0, 0, 0)

    def write(pipe: redis.client.Pipeline) -> None:
        nonlocal counts
        existing: list[Entry] = pipe.xrange(STREAM)
        entries = rebuilt(existing, days)
        kept = sum(1 for entry in existing if not is_backfilled(entry[1]))
        counts = (kept, len(entries) - kept, len(existing) - kept)
        if dry_run:
            return
        pipe.multi()
        pipe.delete(STREAM)
        for entry_id, fields in entries:
            # No cap here: the service trims at its next write, to the cap it is configured with.
            pipe.xadd(STREAM, fields, id=entry_id)

    r.transaction(write, STREAM)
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


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="say what would change, and change nothing")
    parser.add_argument("--remove", action="store_true", help="take out what this script put in, and add nothing")
    arguments = parser.parse_args()

    days: dict[int, dict[str, Any]] = {}
    if not arguments.remove:
        envelope = ask()
        days = history(envelope)
        if not days:
            reason = portfolio.build_measurement(envelope).get("reason", "the answer holds no history")
            print(f"no history from sc ({reason}); the stream is left as it is", file=sys.stderr)
            return 1

    try:
        kept, added, removed = rebuild(connect(), days, dry_run=arguments.dry_run)
    except redis.exceptions.RedisError as error:
        print(f"cannot rebuild the stream, it is as it was: {error}", file=sys.stderr)
        return 1

    would = "would be " if arguments.dry_run else ""
    print(f"{kept} entries of the service {would}kept, {removed} backfilled {would}taken out, {added} {would}put in")
    if days and not added:
        print("the broker's history does not reach further back than the stream does")
    return 0


if __name__ == "__main__":
    sys.exit(main())
