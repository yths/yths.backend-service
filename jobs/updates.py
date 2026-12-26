"""Publish the number of outstanding system package updates."""

import logging
from typing import Any

import schedule

import shared.publish
import shared.update_count

logger = logging.getLogger(__name__)

STREAM = "updates"
MAXLEN = shared.publish.DEFAULT_MAXLEN
PAYLOAD = "`outstanding_updates: int`"


def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    """Hourly, because the answer only changes when a mirror does.

    The count also moves the moment a transaction finishes, which no interval can catch;
    `helper/pacman_post_transaction.py` publishes to this same stream from a pacman hook so
    the consumer does not show a stale number for the rest of the hour.
    """
    return scheduler.every().hour


def collect(credentials: dict[str, str]) -> dict[str, Any]:
    try:
        outstanding = shared.update_count.count_outstanding_updates()
    except OSError:
        logger.exception("could not identify the distribution")
        outstanding = 0
    return {"outstanding_updates": outstanding}
