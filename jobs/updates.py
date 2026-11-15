"""The number of outstanding package updates.

The counting lives in ``update_count.py`` at the repository root, because the pacman hook
installs it to /usr/local/bin on its own; this module only publishes the result.
"""

import logging

import redis

import update_count
from jobs import publish

logger = logging.getLogger(__name__)


def run(r: redis.Redis) -> None:
    outstanding = 0
    try:
        outstanding = update_count.count_outstanding_updates()
    except OSError as error:
        # /etc/os-release is unreadable.
        logger.warning("updates: cannot identify the distribution: %s", error)
    publish(r, "updates", {"outstanding_updates": outstanding})
