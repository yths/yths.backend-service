"""Publish whether a VPN tunnel is up, and which city it terminates in."""

import logging
import os
import shutil
import subprocess
from typing import Any

import schedule

import shared.publish
import shared.subprocess_safe

logger = logging.getLogger(__name__)

STREAM = "vpn"
MAXLEN = shared.publish.DEFAULT_MAXLEN
PAYLOAD = "`connected: bool`, `country: str`, `city: str`"

#: The kernel creates one of these the moment a tunnel comes up: ``nordlynx`` for NordLynx
#: (WireGuard), ``nordtun`` for the OpenVPN transport.
TUNNEL_INTERFACES = ("nordlynx", "nordtun")


def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    return scheduler.every(10).seconds


def is_connected() -> bool:
    """Whether a tunnel interface exists.

    ``/sys/class/net/<iface>`` is the kernel's own view of the link, so this cannot drift
    with a CLI output change or report a transient daemon error as a disconnection.
    """
    return any(os.path.exists(f"/sys/class/net/{name}") for name in TUNNEL_INTERFACES)


def parse_status(output: str) -> dict[str, str]:
    """Pull country and city out of ``nordvpn status`` output; missing fields stay empty."""
    location = {"country": "", "city": ""}
    for line in output.strip().splitlines():
        if line.startswith("Country:"):
            location["country"] = line.split(":", 1)[1].strip()
        elif line.startswith("City:"):
            location["city"] = line.split(":", 1)[1].strip()
    return location


def collect(credentials: dict[str, str]) -> dict[str, Any]:
    """The link state always; the location only while the link is up.

    Country and city are not exposed under ``/sys``, so they cost a subprocess -- which is
    why it is spent only when the cheap check already said there is something to describe.
    """
    connected = is_connected()
    location = {"country": "", "city": ""}
    if connected and shutil.which("nordvpn") is not None:
        try:
            result = shared.subprocess_safe.run(["nordvpn", "status"], timeout=5)
            location = parse_status(result.stdout)
        except subprocess.SubprocessError:
            logger.warning("nordvpn status did not return in time")
    return {"connected": connected, **location}
