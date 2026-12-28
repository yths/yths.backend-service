#!/usr/bin/env python3
"""Give the ``portfolio`` stream the past it was not running for, from the broker's own history.

``jobs/portfolio.py`` records the portfolio from the day the service first ran. The broker
remembers further back: ``sc broker chart --timeframe max --json`` answers with one point a
day since the portfolio was opened, each the valuation and the absolute return up to then.
This puts those days into the stream, each at the time the broker valued it, before the
first reading the service wrote itself.

An existing stream takes no older entries, so it is written again in one transaction with
the past in front and every entry of the service as it was: ``stream_rebuild.py`` does
that, and says how.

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
import subprocess
import sys
from typing import Any

import redis
import redis.exceptions

import stream_rebuild
import subprocess_safe
from jobs import portfolio

STREAM = "portfolio"

#: The whole history, a point a day. The shorter timeframes are finer and reach less far.
COMMAND = ("broker", "chart", "--timeframe", "max", "--json")
#: One answer is up to three requests, as for the overview.
TIMEOUT = 30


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


def rebuild(r: redis.Redis, days: dict[int, dict[str, Any]], *, dry_run: bool = False) -> tuple[int, int, int]:
    """Write the stream again with ``days`` in it; returns how many entries were kept, put
    in and taken out."""
    return stream_rebuild.rebuild(r, STREAM, days, dry_run=dry_run)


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
        counts = rebuild(stream_rebuild.connect(), days, dry_run=arguments.dry_run)
    except redis.exceptions.RedisError as error:
        print(f"cannot rebuild the stream, it is as it was: {error}", file=sys.stderr)
        return 1

    print(stream_rebuild.report(counts, dry_run=arguments.dry_run))
    if days and not counts[1]:
        print("the broker's history does not reach further back than the stream does")
    return 0


if __name__ == "__main__":
    sys.exit(main())
