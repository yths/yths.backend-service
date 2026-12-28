"""Whether the NordVPN tunnel is up, and where it exits."""

import logging
import pathlib
import shutil
import subprocess

import redis

import subprocess_safe
from jobs import publish

logger = logging.getLogger(__name__)

#: NordLynx (WireGuard) is NordVPN's default tunnel; nordtun is the OpenVPN one.
INTERFACES = ("nordlynx", "nordtun")


def connected() -> bool:
    """Whether a NordVPN tunnel is up. ``/sys/class/net/<iface>`` is the kernel's view of the
    link, so it cannot drift with CLI output changes or transient daemon errors."""
    return any(pathlib.Path("/sys/class/net", name).exists() for name in INTERFACES)


def parse_status(text: str) -> tuple[str, str]:
    """``(country, city)`` from ``nordvpn status``; empty strings where a line is absent."""
    country = city = ""
    for line in text.splitlines():
        if line.startswith("Country:"):
            country = line.split(":", 1)[1].strip()
        elif line.startswith("City:"):
            city = line.split(":", 1)[1].strip()
    return country, city


def run(r: redis.Redis) -> None:
    is_connected = connected()
    country = city = ""
    # Country and city are not exposed under /sys, so the CLI is called only while the link
    # is up -- most ticks skip the subprocess entirely.
    if is_connected and shutil.which("nordvpn") is not None:
        try:
            country, city = parse_status(subprocess_safe.run(["nordvpn", "status"], timeout=5).stdout)
        except (OSError, subprocess.SubprocessError) as error:
            logger.warning("vpn: nordvpn status failed: %s", error)
    publish(r, "vpn", {"connected": is_connected, "country": country, "city": city})
