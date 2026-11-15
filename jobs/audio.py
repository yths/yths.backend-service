"""Mute state, volume and the active sink of the default audio output, via ``pactl``."""

import json
import logging
import subprocess

import redis

import subprocess_safe
from jobs import publish

logger = logging.getLogger(__name__)


def _detect_active_sink() -> str | None:
    """Return the description of the sink currently producing audio.

    Prefers the default sink if it is RUNNING; otherwise any RUNNING sink; otherwise the
    default sink, so a client has somewhere sensible to land when audio resumes. Returns
    ``None`` if pactl is unavailable or its output cannot be parsed.
    """
    try:
        sinks = json.loads(subprocess_safe.run(["pactl", "--format=json", "list", "sinks"], timeout=5).stdout)
        default = subprocess_safe.run(["pactl", "get-default-sink"], timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(sinks, list):
        return None

    sinks = [s for s in sinks if isinstance(s, dict)]
    by_name = {s.get("name"): s for s in sinks}
    running = [s for s in sinks if s.get("state") == "RUNNING"]

    chosen = None
    if default in by_name and by_name[default].get("state") == "RUNNING":
        chosen = by_name[default]
    elif running:
        chosen = running[0]
    elif default in by_name:
        chosen = by_name[default]
    return None if chosen is None else chosen.get("description")


def run(r: redis.Redis) -> None:
    muted = False
    volume = 0
    try:
        result = subprocess_safe.run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"], timeout=5)
        result.check_returncode()
        muted = result.stdout.strip().split(" ")[-1] == "yes"
        result = subprocess_safe.run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], timeout=5)
        result.check_returncode()
        percentage = result.stdout.partition("/")[2].partition("/")[0].strip()
        if not percentage.endswith("%"):
            raise ValueError(f"unexpected pactl volume output: {result.stdout!r}")
        volume = int(percentage.removesuffix("%"))
    except subprocess.CalledProcessError as error:
        logger.warning("audio: %s: %s", error, error.stderr.strip())
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        logger.warning("audio: %s", error)

    measurement: dict[str, object] = {"muted": muted, "volume": volume}
    active_sink = _detect_active_sink()
    if active_sink:
        measurement["active_sink"] = active_sink
    publish(r, "audio", measurement)
