"""Publish where this machine is, and when the sun rises and sets there."""

import logging
from typing import Any

import requests
import schedule

import shared.publish

logger = logging.getLogger(__name__)

STREAM = "location"
MAXLEN = shared.publish.DEFAULT_MAXLEN
PAYLOAD = (
    "`latitude: float`, `longitude: float`, `ip_address: str`, `timezone: str`, "
    "`sunrise: str`, `sunset: str`"
)

GEOLOCATION_URL = "https://ipinfo.io"
SUN_URL = "https://api.sunrisesunset.io/json"
TIMEOUT = 5


def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    """Hourly, on the half hour, because both answers change slowly and cost an API call."""
    return scheduler.every().hour.at(":30")


def _get(url: str, parameters: dict[str, Any]) -> Any:
    """GET ``url`` and decode its JSON, raising ``RequestException`` on any HTTP failure."""
    response = requests.get(url, params=parameters, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def collect(credentials: dict[str, str]) -> dict[str, Any] | None:
    """Geolocate the public IP, then look up that location's sunrise and sunset.

    Returns ``None`` -- publishing nothing -- when either call fails or no token is
    configured. This is the one job that skips rather than publishing a degraded reading,
    because the payload is a composite: half of it, or a coordinate with someone else's
    sunset beside it, is worse than the previous entry the consumer already has. What the
    consumer does with an ageing entry is its decision to make; a wrong one is not.
    """
    token = credentials.get("IPINFO_TOKEN")
    if not token:
        return None
    try:
        located = _get(GEOLOCATION_URL, {"token": token})
        latitude, longitude = (float(part) for part in located["loc"].split(","))
        timezone = located["timezone"]
        sun = _get(
            SUN_URL,
            {"lat": latitude, "lng": longitude, "timezone": timezone, "time_format": "24"},
        )
        return {
            "latitude": latitude,
            "longitude": longitude,
            "ip_address": located["ip"],
            "timezone": timezone,
            "sunrise": sun["results"]["sunrise"],
            "sunset": sun["results"]["sunset"],
        }
    except requests.exceptions.RequestException as error:
        # Class name only. The API token travels in the query string, and every requests
        # exception carries the URL it failed on -- so the message must not reach the log.
        logger.warning("%s from an endpoint", type(error).__name__)
        return None
    except (KeyError, TypeError, ValueError):
        logger.exception("an endpoint answered in a shape this job cannot read")
        return None
