#!/usr/bin/env python3
"""Draw ``docs/preview/streams.svg``, the picture in the README.

The picture is ``redis_debug.py`` itself, not a mock-up of it, reading one staged entry per
stream in place of a Redis server: a real desktop's streams say where it is, what its IP
address is and what a portfolio is worth. Run it again after adding a stream or changing a
payload, and commit the result:

    python3 capture_preview.py
"""

import datetime
import io
import json
import pathlib
import sys
import time
from collections.abc import Iterator
from typing import Any, cast
from unittest import mock

import redis
from rich.console import Console

import jobs
import redis_debug

OUTPUT = pathlib.Path(__file__).parent / "docs" / "preview" / "streams.svg"
WIDTH = 132

#: The moment the picture is taken at, fixed so that drawing it twice gives the same file.
NOW = datetime.datetime(2026, 11, 15, 13, 0, tzinfo=datetime.UTC)
DAY = 86400


def _at(**delta: float) -> str:
    return (NOW + datetime.timedelta(**delta)).isoformat()


#: One entry per stream: ``(seconds between entries, age of the newest, measurement)``. Each
#: measurement has the shape its job publishes, as docs/notes.md lists it, with invented values.
STAGED: dict[str, tuple[int, float, dict[str, Any]]] = {
    "activity": (
        1,
        0.4,
        {
            "available": True,
            "idle": 12,
            "screensaver": {"timeout": 300, "cycle": 600},
            "dpms": {"enabled": True, "standby": 600, "suspend": 600, "off": 600},
        },
    ),
    "audio": (1, 0.4, {"muted": False, "volume": 45, "active_sink": "Built-in Audio Analog Stereo"}),
    "backlight": (1, 0.4, {"devices": {"intel_backlight": {"brightness": 7200, "max_brightness": 19200}}}),
    "bluetooth": (1, 0.4, {"00:11:22:33:44:55": {"name": "Headphones", "capacity": 80}}),
    "broadcast": (1, 0.4, {"streaming": False, "obs": True}),
    "claude_usage": (
        30,
        12,
        {
            "available": True,
            "fetched_at": _at(seconds=-42),
            "age": 42,
            "limits": [
                {"kind": "session", "percent": 42, "resets_at": _at(hours=1), "resets_in": 3600},
                {"kind": "weekly_all", "percent": 7, "resets_at": _at(days=3), "resets_in": 259200},
            ],
            "extra_usage": {"is_enabled": False},
            "five_hour": {"utilization": 42.0, "resets_at": _at(hours=1), "resets_in": 3600},
            "seven_day": {"utilization": 7.0, "resets_at": _at(days=3), "resets_in": 259200},
            "stale": False,
        },
    ),
    "health": (
        10,
        4,
        {
            "jobs": {
                "audio": {"interval": 1, "last_success": _at(seconds=-4), "age": 0},
                "location": {"interval": 10, "last_success": _at(seconds=-9), "age": 5},
                "updates": {"interval": 3600, "last_success": _at(minutes=-40), "age": 2396},
            }
        },
    ),
    "location": (
        3600,
        1800,
        {
            "latitude": 52.52,
            "longitude": 13.405,
            # From 203.0.113.0/24, the block reserved for documentation.
            "ip_address": "203.0.113.7",
            "timezone": "Europe/Berlin",
            "sunrise": "2026-11-15T07:25:00+01:00",
            "sunset": "2026-11-15T16:14:00+01:00",
            "vpn": False,
        },
    ),
    "portfolio": (
        300,
        180,
        {
            "available": True,
            "total": 12345.67,
            "securities": 12000.0,
            "crypto": 345.67,
            "valued_at": _at(minutes=-4),
            "returns": {"intraday": -12.5, "one_week": 80.25, "year_to_date": 950.0, "max": 2345.67},
        },
    ),
    "power_supply": (
        1,
        0.4,
        {
            "grid": True,
            "batteries": {"BAT0": {"capacity": "87", "status": "Charging", "health": 94.2, "cycle_count": 212}},
            "tlp": {"enabled": True, "profile": "balanced", "power_source": "AC"},
        },
    ),
    "updates": (3600, 2400, {"outstanding_updates": 3}),
    "vpn": (10, 6, {"connected": True, "country": "Germany", "city": "Frankfurt"}),
    # Written when a measurement arrives, so the newest entry is as old as the last weigh-in.
    "withings": (
        DAY,
        5 * 3600,
        {
            "available": True,
            "measured_at": _at(hours=-5, minutes=-3),
            "metrics": {
                "fat_ratio": {"value": 21.4, "measured_at": _at(hours=-5, minutes=-3)},
                "systolic": {"value": 118.0, "measured_at": _at(days=-2)},
                "weight": {"value": 70.25, "measured_at": _at(hours=-5, minutes=-3)},
            },
        },
    ),
}


class StagedStreams:
    """As much of ``redis.Redis`` as ``redis_debug.render`` calls, answering from ``STAGED``."""

    def scan_iter(self, match: str = "*", count: int | None = None) -> Iterator[bytes]:
        return (name.encode() for name in STAGED)

    def type(self, key: bytes) -> bytes:
        return b"stream"

    def xlen(self, key: bytes) -> int:
        """What a day of the stream's cadence leaves in it, under the cap every stream has."""
        stream = key.decode()
        return min(jobs.maxlen(stream), DAY // STAGED[stream][0])

    def xrevrange(self, key: bytes, count: int | None = None) -> list[tuple[bytes, dict[bytes, bytes]]]:
        _every, age, measurement = STAGED[key.decode()]
        entry_id = f"{int((NOW.timestamp() - age) * 1000)}-0".encode()
        return [(entry_id, {b"measurement": json.dumps(measurement).encode()})]


def draw() -> str:
    """The viewer over the staged streams, as an SVG document."""
    console = Console(record=True, width=WIDTH, file=io.StringIO(), force_terminal=True, color_system="truecolor")
    # The viewer's title names the server it reads and its ages count from the clock: both
    # are pinned to what a default installation shows at ``NOW``.
    with (
        mock.patch.multiple(redis_debug, HOST="localhost", PORT=6379, DB=1),
        mock.patch.object(time, "time", return_value=NOW.timestamp()),
    ):
        console.print(redis_debug.render(cast("redis.Redis", StagedStreams()), time.monotonic(), None))
    return console.export_svg(title="python3 redis_debug.py")


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(draw(), encoding="utf-8")
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
