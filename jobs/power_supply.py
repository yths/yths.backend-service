"""Publish mains and battery state: whether the machine is on grid power, and each cell's
charge."""

import logging
import os
from typing import Any

import schedule

import shared.publish

logger = logging.getLogger(__name__)

STREAM = "power_supply"
MAXLEN = shared.publish.DEFAULT_MAXLEN
PAYLOAD = "`grid: bool`, `batteries: { <name>: { \"capacity\": str, \"status\": str } }`"

POWER_SUPPLY_PATH = "/sys/class/power_supply/"


def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    return scheduler.every().second


def collect(credentials: dict[str, str]) -> dict[str, Any]:
    """Read every ``BAT*`` under ``/sys/class/power_supply/``.

    ``grid`` is false as soon as one battery reports ``Discharging``, rather than being read
    from the ``AC*`` supply: a docked machine can have mains present and still be draining,
    and the widget's question is which of the two is happening.
    """
    grid = True
    batteries: dict[str, dict[str, str]] = {}
    try:
        for filename in os.listdir(POWER_SUPPLY_PATH):
            if not filename.startswith("BAT"):
                continue
            with open(os.path.join(POWER_SUPPLY_PATH, filename, "capacity")) as handle:
                capacity = handle.read().strip()
            with open(os.path.join(POWER_SUPPLY_PATH, filename, "status")) as handle:
                status = handle.read().strip()
            if status == "Discharging":
                grid = False
            batteries[filename] = {"capacity": capacity, "status": status}
    except OSError:
        logger.exception("reading %s failed", POWER_SUPPLY_PATH)
    return {"grid": grid, "batteries": batteries}
