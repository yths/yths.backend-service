"""Geolocation of the public IP address, with that day's sunrise and sunset.

Clients use sunrise and sunset to switch between light and dark themes. The position is
ipinfo.io's estimate for the public address, so behind a VPN it is the exit server's; the
``vpn`` flag says which one a client is looking at.

The position holds for as long as the machine stays on the network it was looked up on, so
the job runs often and asks seldom: once an hour, and whenever the network has changed --
the VPN tunnel came up or went, the default route moved, or its link dropped and returned,
which is what waking up somewhere else looks like. A lookup that fails is tried again soon,
then less and less often.
"""

import datetime
import logging
import pathlib
import time
from typing import Any

import redis
import requests

from jobs import publish, vpn

logger = logging.getLogger(__name__)

IPINFO_URL = "https://ipinfo.io/json"
SUNRISE_URL = "https://api.sunrisesunset.io/json"

#: How long a position is trusted on a network that has not changed.
REFRESH_EVERY = datetime.timedelta(hours=1)
#: How long after a failed lookup the next one follows; doubled per failure in a row, up to
#: ``REFRESH_EVERY``.
RETRY_AFTER = datetime.timedelta(seconds=30)

ROUTES = pathlib.Path("/proc/net/route")
_DESTINATION, _GATEWAY, _METRIC, _MASK = 1, 2, 6, 7


def default_route(path: pathlib.Path = ROUTES) -> tuple[str, str] | None:
    """``(interface, gateway)`` of the IPv4 default route the kernel prefers, or ``None``."""
    best: tuple[int, str, str] | None = None
    try:
        with path.open(encoding="ascii") as handle:
            rows = [line.split() for line in handle.readlines()[1:]]
    except (OSError, ValueError):
        return None
    for row in rows:
        if len(row) <= _MASK or row[_DESTINATION] != "00000000" or row[_MASK] != "00000000":
            continue
        try:
            metric = int(row[_METRIC])
        except ValueError:
            continue
        if best is None or metric < best[0]:
            best = (metric, row[0], row[_GATEWAY])
    return None if best is None else best[1:]


def carrier_changes(interface: str) -> str | None:
    """How often the link of ``interface`` has gone down or come up, as the kernel counts it.

    Two networks can hand out the same gateway address; the link dropping in between is what
    tells a move from one to the other apart from staying put.
    """
    try:
        return pathlib.Path("/sys/class/net", interface, "carrier_changes").read_text(encoding="ascii").strip()
    except OSError:
        return None


def network() -> tuple[Any, ...]:
    """What the machine reaches the internet through. It compares unequal after a change."""
    route = default_route()
    return (vpn.connected(), route, carrier_changes(route[0]) if route else None)


class Schedule:
    """Decides, tick by tick, whether the position has to be looked up again.

    The clock is the wall clock, which unlike the monotonic one runs on through a suspend:
    a machine that slept through the night is due the moment it wakes.
    """

    def __init__(self, network: Any = network, clock: Any = time.time) -> None:
        self.network = network
        self.clock = clock
        self.seen: tuple[Any, ...] | None = None
        self.changed = False
        self.next_lookup = 0.0
        self.retry = RETRY_AFTER
        self.failing = False

    def due(self) -> bool:
        seen, self.seen = self.seen, self.network()
        if seen is not None and seen != self.seen:
            # Not yet: a tunnel is up before traffic takes it, and a link before it has an
            # address. A lookup now would record the old position under the new flag. The
            # network has to look the same on two ticks in a row first.
            self.changed = True
            self.retry = RETRY_AFTER
            return False
        return self.changed or self.clock() >= self.next_lookup

    def done(self, found: bool) -> None:
        self.changed = False
        if found:
            self.next_lookup = self.clock() + REFRESH_EVERY.total_seconds()
            self.retry = RETRY_AFTER
        else:
            self.next_lookup = self.clock() + self.retry.total_seconds()
            self.retry = min(self.retry * 2, REFRESH_EVERY)
        self.failing = not found


#: Everything an API that is unreachable, or answers with something else, makes ``lookup`` raise.
LOOKUP_ERRORS = (requests.exceptions.RequestException, ValueError, KeyError, TypeError)


def lookup(token: str) -> dict[str, Any]:
    """The ``location`` payload. Raises one of ``LOOKUP_ERRORS`` unless both APIs answer."""
    # The token goes in a header rather than the query string, where it would be written
    # into any proxy or debug log that records URLs.
    response = requests.get(IPINFO_URL, headers={"Authorization": f"Bearer {token}"}, timeout=5)
    response.raise_for_status()
    data = response.json()
    latitude, longitude = (float(part) for part in data["loc"].split(","))
    ip_address = data["ip"]
    timezone = data["timezone"]
    via_vpn = vpn.connected()

    response = requests.get(
        SUNRISE_URL,
        params={"lat": latitude, "lng": longitude, "timezone": timezone, "time_format": 24},
        timeout=5,
    )
    response.raise_for_status()
    results = response.json()["results"]
    return {
        "latitude": latitude,
        "longitude": longitude,
        "ip_address": ip_address,
        "timezone": timezone,
        "sunrise": results["sunrise"],
        "sunset": results["sunset"],
        "vpn": via_vpn,
    }


_schedule = Schedule()


def run(r: redis.Redis, token: str | None = None) -> None:
    if not token or not _schedule.due():
        return
    # A composite payload: a partial one would mislead clients, so unlike most jobs this one
    # publishes nothing on failure and leaves the previous entry standing.
    try:
        measurement = lookup(token)
    except LOOKUP_ERRORS as error:
        # Said once per outage: the retries that follow would repeat it every few minutes.
        level = logging.DEBUG if _schedule.failing else logging.WARNING
        logger.log(level, "location: lookup failed, trying again: %s: %s", type(error).__name__, error)
        _schedule.done(found=False)
        return
    _schedule.done(found=True)
    publish(r, "location", measurement)
