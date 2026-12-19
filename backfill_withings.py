#!/usr/bin/env python3
"""Give the ``withings`` stream the past it was not running for, from the account's own history.

``jobs/withings.py`` records a measurement from the day the service first read the account,
and starts with one entry for everything the account held until then. Withings keeps every
measurement: this asks for all of them and puts an entry into the stream for each moment
that changed what was known, at the time it was measured, before the first reading the
service wrote itself.

An existing stream takes no older entries, so it is written again in one transaction with
the past in front and every entry of the service as it was: ``stream_rebuild.py`` does
that, and says how.

An entry put here says so, with ``backfilled: true``. Running this again replaces those
entries with the account's current history and leaves the rest alone; ``--remove`` takes
them out. It signs in as the service does, so ``withings_login.py`` has to have run.

    python3 backfill_withings.py --dry-run
    python3 backfill_withings.py
"""

import argparse
import sys
from collections.abc import Iterable
from typing import Any

import redis.exceptions

import stream_rebuild
import withings_login
from jobs import withings


def history(groups: Iterable[Any]) -> dict[int, dict[str, Any]]:
    """The payload for each moment in ``groups`` that changed the state, by its millisecond.

    ``groups`` are measure groups as the API answers them. The payload is the stream's own:
    everything known at that moment, and not only what was measured then.
    """
    return {
        measured * 1000: {**withings.build_measurement(state), "backfilled": True}
        for measured, state in withings.replay({}, groups)
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="say what would change, and change nothing")
    parser.add_argument("--remove", action="store_true", help="take out what this script put in, and add nothing")
    arguments = parser.parse_args()

    past: dict[int, dict[str, Any]] = {}
    if not arguments.remove:
        client_id, client_secret = withings_login.read_credentials()
        try:
            if not client_id or not client_secret:
                raise withings.Unavailable("not_configured")
            groups, _answered = withings.fetch(withings.Tokens(), client_id, client_secret, 0)
        except withings.Unavailable as error:
            print(f"no history from Withings ({error}); the stream is left as it is", file=sys.stderr)
            return 1
        past = history(groups)
        if not past:
            print("the account holds no measurements; the stream is left as it is", file=sys.stderr)
            return 1

    try:
        counts = stream_rebuild.rebuild(
            stream_rebuild.connect(), withings.STREAM, past, dry_run=arguments.dry_run
        )
    except redis.exceptions.RedisError as error:
        print(f"cannot rebuild the stream, it is as it was: {error}", file=sys.stderr)
        return 1

    print(stream_rebuild.report(counts, dry_run=arguments.dry_run))
    if past and not counts[1]:
        print("the account's history does not reach further back than the stream does")
    return 0


if __name__ == "__main__":
    sys.exit(main())
