#!/usr/bin/env python3
"""Publish the outstanding-updates count immediately after a pacman transaction.

`jobs/updates.py` polls hourly, which is the right cadence for a number that only changes
when a mirror does -- but it is the wrong one for the moment the user themselves changes it.
Installed as a pacman ``PostTransaction`` hook, this script publishes to the same stream so
the count a consumer shows is correct the second the transaction ends.

The hook runs as root, and neither ``checkupdates`` nor ``yay`` will. So when invoked as
root the script re-execs itself through ``runuser`` as the lowest-UID regular user before
counting anything.
"""

import logging
import os
import pwd
import sys

# Resolved through any symlink, so the installed copy under /usr/local/lib finds the modules
# beside it exactly the way a run from the clone does.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

import redis.exceptions

import jobs.updates
import shared.publish
import shared.update_count

#: This file, resolved through the /usr/local/bin symlink the pacman hook invokes, so the
#: re-exec below lands on the same copy rather than on whatever the symlink points at next.
SCRIPT_PATH = os.path.realpath(__file__)

#: A regular user, as opposed to a system account: Arch's ``useradd`` allocates from 1000,
#: and 60000 is above every reserved range a desktop install uses.
UID_RANGE = range(1000, 60000)

logger = logging.getLogger("pacman-hook")


def _primary_user() -> pwd.struct_passwd | None:
    """Lowest-UID regular user with a real login shell, or ``None``."""
    candidates = [
        entry
        for entry in pwd.getpwall()
        if entry.pw_uid in UID_RANGE and not entry.pw_shell.endswith(("nologin", "false"))
    ]
    return min(candidates, key=lambda entry: entry.pw_uid) if candidates else None


def drop_privileges() -> int:
    """Re-exec as the primary user. Returns non-zero only if there is nobody to become."""
    user = _primary_user()
    if user is None:
        logger.error("no regular user available; cannot drop privileges")
        return 1
    os.execvp(
        "runuser", ["runuser", "-u", user.pw_name, "--", sys.executable, SCRIPT_PATH]
    )
    return 0  # unreachable: execvp either replaces this process or raises


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")

    if os.geteuid() == 0:
        return drop_privileges()

    try:
        outstanding = shared.update_count.count_outstanding_updates()
    except OSError:
        logger.exception("update count failed")
        outstanding = 0

    try:
        shared.publish.publish(
            shared.publish.connect(),
            jobs.updates.STREAM,
            {"outstanding_updates": outstanding},
            maxlen=jobs.updates.MAXLEN,
        )
    except redis.exceptions.RedisError:
        logger.exception("redis write failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
