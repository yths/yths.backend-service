"""Mute state, volume and the active sink of the default audio output, via ``pactl``."""

import json
import logging
import subprocess
from typing import Any

import redis

import subprocess_safe
from jobs import publish

logger = logging.getLogger(__name__)


def read_sinks() -> tuple[list[dict[str, Any]], str]:
    """Every sink ``pactl`` knows about, and the name of the default one.

    ``list sinks`` already carries the mute flag and the volume of every sink, so the default
    sink's are read from it: two subprocesses a second, and JSON rather than the prose of
    ``get-sink-mute`` and ``get-sink-volume``. Raises ``OSError``, ``SubprocessError`` or
    ``ValueError`` when pactl is missing, fails or does not answer with JSON, and ``TypeError``
    when the JSON is not a list.
    """
    listed = subprocess_safe.run(["pactl", "--format=json", "list", "sinks"], timeout=5)
    listed.check_returncode()
    default = subprocess_safe.run(["pactl", "get-default-sink"], timeout=5)
    default.check_returncode()
    sinks = json.loads(listed.stdout)
    if not isinstance(sinks, list):
        raise TypeError(f"unexpected pactl sink list: {listed.stdout[:80]!r}")
    return [sink for sink in sinks if isinstance(sink, dict)], default.stdout.strip()


def _volume(sink: dict[str, Any]) -> int:
    """The first channel's volume as a whole percent; 0, and a warning, where there is none."""
    channels = sink.get("volume")
    first = next(iter(channels.values()), None) if isinstance(channels, dict) else None
    percentage = first.get("value_percent") if isinstance(first, dict) else None
    try:
        if not isinstance(percentage, str) or not percentage.strip().endswith("%"):
            raise ValueError(percentage)
        return int(percentage.strip().removesuffix("%"))
    except ValueError:
        logger.warning("audio: unexpected pactl volume: %r", channels)
        return 0


def _active_sink(sinks: list[dict[str, Any]], default: dict[str, Any] | None) -> dict[str, Any] | None:
    """The sink currently producing audio.

    Prefers the default sink if it is RUNNING; otherwise any RUNNING sink; otherwise the
    default sink, so a client has somewhere sensible to land when audio resumes.
    """
    if default is not None and default.get("state") == "RUNNING":
        return default
    running = [sink for sink in sinks if sink.get("state") == "RUNNING"]
    return running[0] if running else default


def measure(sinks: list[dict[str, Any]], default_name: str) -> dict[str, Any]:
    """The ``audio`` payload for what ``pactl`` reported."""
    default = next((sink for sink in sinks if sink.get("name") == default_name), None)
    measurement: dict[str, Any] = {
        "muted": bool(default.get("mute", False)) if default else False,
        "volume": _volume(default) if default else 0,
    }
    active = _active_sink(sinks, default)
    if active is not None and active.get("description"):
        measurement["active_sink"] = active["description"]
    return measurement


def run(r: redis.Redis) -> None:
    measurement: dict[str, Any] = {"muted": False, "volume": 0}
    try:
        measurement = measure(*read_sinks())
    except subprocess.CalledProcessError as error:
        logger.warning("audio: %s: %s", error, (error.stderr or "").strip())
    except (OSError, subprocess.SubprocessError, TypeError, ValueError) as error:
        logger.warning("audio: %s", error)
    publish(r, "audio", measurement)
