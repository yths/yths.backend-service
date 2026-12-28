#!/usr/bin/env python3
"""Push the current outstanding-updates count to redis.

Invoked by the pacman PostTransaction hook so the dashboard reflects the
new state immediately instead of waiting up to an hour for the next tick
of job_updates in monitor.py.

When invoked as root (the pacman-hook case), re-execs itself via runuser
as the lowest-UID regular user (a UID in the range /etc/login.defs gives to
regular users, with a real login shell) before counting updates, since
checkupdates and yay refuse to run as root.
"""

import json
import logging
import os
import pathlib
import pwd
import sys

import redis
import redis.exceptions

# Allow the import below to find update_count whether the script is run
# from the repo or installed alongside it to /usr/local/bin/.
sys.path.insert(0, str(pathlib.Path(__file__).absolute().parent))
import update_count

logger = logging.getLogger("pacman-redis-updates")

HOST = os.environ.get("BACKEND_REDIS_HOST", "localhost")
PORT = int(os.environ.get("BACKEND_REDIS_PORT", "6379"))
DB = int(os.environ.get("BACKEND_REDIS_DB", "1"))


LOGIN_DEFS = pathlib.Path("/etc/login.defs")
#: What useradd falls back to where login.defs does not say, and what most distributions ship.
DEFAULT_UID_RANGE = (1000, 60000)


def _uid_range(path: pathlib.Path = LOGIN_DEFS) -> tuple[int, int]:
    """The UIDs this distribution gives to regular users, both ends included.

    ``UID_MIN`` and ``UID_MAX`` of login.defs are the distribution's own statement of it:
    useradd allocates from that range, and a system that starts its users elsewhere says so
    there.
    """
    found: dict[str, int] = {}
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                fields = line.split("#", 1)[0].split()
                if len(fields) == 2 and fields[0] in ("UID_MIN", "UID_MAX"):
                    try:
                        found[fields[0]] = int(fields[1], 0)
                    except ValueError:
                        continue
    except OSError:
        pass
    return found.get("UID_MIN", DEFAULT_UID_RANGE[0]), found.get("UID_MAX", DEFAULT_UID_RANGE[1])


def _primary_user() -> pwd.struct_passwd | None:
    """Lowest-UID regular user with a real login shell, or None."""
    lowest, highest = _uid_range()
    candidates = [
        e for e in pwd.getpwall() if lowest <= e.pw_uid <= highest and not e.pw_shell.endswith(("nologin", "false"))
    ]
    return min(candidates, key=lambda e: e.pw_uid) if candidates else None


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    if os.geteuid() == 0:
        user = _primary_user()
        if user is None:
            logger.error("no regular user available; cannot drop privileges")
            return
        os.execvp(
            "runuser",
            ["runuser", "-u", user.pw_name, "--", sys.executable, str(pathlib.Path(__file__).absolute())],
        )

    # None is "not known", which a count of 0 would hide: see update_count.UncountableError.
    outstanding: int | None = None
    try:
        outstanding = update_count.count_outstanding_updates()
    except OSError:
        logger.exception("update count failed")
    except update_count.UncountableError as error:
        logger.warning("updates cannot be counted: %s", error)

    try:
        r = redis.Redis(
            host=HOST,
            port=PORT,
            db=DB,
            socket_timeout=5,
            socket_connect_timeout=2,
        )
        # Not trimmed here: the service trims the stream to its configured cap with its own
        # hourly entry, and a cap copied into this file would undo a larger one.
        r.xadd("updates", {"measurement": json.dumps({"outstanding_updates": outstanding})})
    except redis.exceptions.RedisError:
        logger.exception("redis write failed")


if __name__ == "__main__":
    main()
