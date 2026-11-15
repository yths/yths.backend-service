"""Geolocation of the public IP address, with that day's sunrise and sunset.

Clients use sunrise and sunset to switch between light and dark themes. The position is
ipinfo.io's estimate for the public address, so behind a VPN it is the exit server's; the
``vpn`` flag says which one a client is looking at.
"""

import logging

import redis
import requests

from jobs import publish, vpn

logger = logging.getLogger(__name__)

IPINFO_URL = "https://ipinfo.io/json"
SUNRISE_URL = "https://api.sunrisesunset.io/json"


def run(r: redis.Redis, token: str | None = None) -> None:
    # A composite payload: a partial one would mislead clients, so unlike every other job
    # this one publishes nothing on failure and leaves the previous entry standing.
    if not token:
        return
    try:
        # The token goes in a header rather than the query string, where it would be
        # written into any proxy or debug log that records URLs.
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
        sunrise = results["sunrise"]
        sunset = results["sunset"]
    except (requests.exceptions.RequestException, ValueError, KeyError, TypeError) as error:
        logger.warning("location: lookup failed: %s: %s", type(error).__name__, error)
        return

    publish(
        r,
        "location",
        {
            "latitude": latitude,
            "longitude": longitude,
            "ip_address": ip_address,
            "timezone": timezone,
            "sunrise": sunrise,
            "sunset": sunset,
            "vpn": via_vpn,
        },
    )
