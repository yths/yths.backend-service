"""Publish the default sink's volume and mute state, and the name of the sink actually
playing."""

import json
import logging
import subprocess
from typing import Any

import schedule

import shared.publish
import shared.subprocess_safe

logger = logging.getLogger(__name__)

STREAM = "audio"
MAXLEN = shared.publish.DEFAULT_MAXLEN
PAYLOAD = (
    "`muted: bool`, `volume: int`, `active_sink: str?` (description of the sink currently "
    "RUNNING; omitted when pactl is unavailable)"
)

RUNNING = "RUNNING"


def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    return scheduler.every().second


def _sinks() -> tuple[list[dict[str, Any]], str] | None:
    """Every sink PulseAudio knows about, and the name of the default one.

    Two calls rather than the four this job used to make. ``list sinks`` already carries the
    mute flag and the per-channel volume of every sink, so asking ``@DEFAULT_SINK@`` for
    them separately was three subprocess spawns a second buying nothing -- and it parsed
    them out of prose (``Volume: front-left: 30446 /  46% / -19.98 dB``) rather than out of
    JSON.
    """
    try:
        listed = shared.subprocess_safe.run(
            ["pactl", "--format=json", "list", "sinks"], timeout=5
        )
        default = shared.subprocess_safe.run(["pactl", "get-default-sink"], timeout=5)
        sinks = json.loads(listed.stdout)
    except (subprocess.SubprocessError, ValueError):
        logger.warning("pactl is unavailable or returned something unparseable")
        return None
    if not isinstance(sinks, list):
        return None
    return [sink for sink in sinks if isinstance(sink, dict)], default.stdout.strip()


def _volume_percent(sink: dict[str, Any]) -> int:
    """The first channel's volume as a whole percent, or 0 if the sink reports none.

    Channels are read as one number because that is what the bar shows; a sink whose
    channels are at different levels is a balance setting, not two volumes.
    """
    channels = sink.get("volume")
    if not isinstance(channels, dict):
        return 0
    for channel in channels.values():
        if isinstance(channel, dict) and isinstance(channel.get("value_percent"), str):
            try:
                return int(channel["value_percent"].strip().rstrip("%"))
            except ValueError:
                return 0
    return 0


def _active_sink(
    sinks: list[dict[str, Any]], default: dict[str, Any] | None
) -> dict[str, Any] | None:
    """The sink currently producing audio.

    Prefers the default sink while it is RUNNING, then any RUNNING sink, then the default
    one -- so when playback stops the consumer keeps naming somewhere sensible instead of
    blanking until audio resumes.
    """
    if default is not None and default.get("state") == RUNNING:
        return default
    running = [sink for sink in sinks if sink.get("state") == RUNNING]
    if running:
        return running[0]
    return default


def measurement(sinks: list[dict[str, Any]], default_name: str) -> dict[str, Any]:
    """Build the published payload from what ``pactl`` reported. Pure; the tests drive it."""
    by_name = {sink.get("name"): sink for sink in sinks}
    default = by_name.get(default_name)

    payload: dict[str, Any] = {
        "muted": bool(default.get("mute", False)) if default else False,
        "volume": _volume_percent(default) if default else 0,
    }
    active = _active_sink(sinks, default)
    if active is not None and active.get("description"):
        payload["active_sink"] = active["description"]
    return payload


def collect(credentials: dict[str, str]) -> dict[str, Any]:
    """Volume and mute of the default sink; ``muted: false, volume: 0`` if pactl fails.

    A failure publishes rather than skipping, because silence in this stream is what the
    consumer renders as *the service is dead* -- a wrong-but-present reading is recoverable
    on the next tick, a gap is not distinguishable from one.
    """
    probed = _sinks()
    if probed is None:
        return {"muted": False, "volume": 0}
    return measurement(*probed)
