"""Screen backlight levels for the ``backlight`` stream.

Every backlight the kernel exposes is under ``/sys/class/backlight/<device>``, readable by
any user, so no ``brightnessctl`` or D-Bus is involved. The raw values are published as they
are: what counts as "right" (a calibrated level, a target) is the client's decision, and a
client holding a raw target can compare it without this side rounding to a percentage first.
"""

import logging
import pathlib
from typing import Any

import redis

from jobs import publish

logger = logging.getLogger(__name__)

BACKLIGHT_ROOT = pathlib.Path("/sys/class/backlight")


def _number(directory: pathlib.Path, name: str) -> int | None:
    try:
        return int((directory / name).read_text().strip())
    except (OSError, ValueError):
        return None


def read_device(directory: pathlib.Path) -> dict[str, Any] | None:
    """``{"brightness", "max_brightness"}`` for one device, or ``None`` when either is
    unreadable. ``actual_brightness`` is the level the hardware reports and is preferred;
    ``brightness`` is the one last requested, which some drivers are the only source of."""
    brightness = _number(directory, "actual_brightness")
    if brightness is None:
        brightness = _number(directory, "brightness")
    maximum = _number(directory, "max_brightness")
    if brightness is None or not maximum:
        return None
    return {"brightness": brightness, "max_brightness": maximum}


def read_devices(root: pathlib.Path = BACKLIGHT_ROOT) -> dict[str, dict[str, Any]]:
    """``{device: state}`` for every readable backlight under ``root``; empty on a machine
    without one, such as a desktop driving external monitors only."""
    devices = {}
    for directory in sorted(root.iterdir()):
        state = read_device(directory)
        if state is not None:
            devices[directory.name] = state
    return devices


def run(r: redis.Redis) -> None:
    try:
        devices = read_devices()
    except OSError as error:
        # No /sys/class/backlight at all, e.g. in a container: report no backlight.
        logger.warning("backlight: %s", error)
        devices = {}
    publish(r, "backlight", {"devices": devices})
