"""Publish whether OBS is running and whether it is broadcasting."""

import logging
import os
from typing import Any

import obsws_python
import obsws_python.error
import schedule

import shared.publish

logger = logging.getLogger(__name__)

STREAM = "broadcast"
MAXLEN = shared.publish.DEFAULT_MAXLEN
PAYLOAD = "`streaming: bool`, `obs: bool`"

HOST = os.environ.get("BACKEND_OBS_HOST", "localhost")
PORT = int(os.environ.get("BACKEND_OBS_PORT", "4455"))

#: Long enough to cross a loopback socket, short enough that a wedged OBS cannot hold the
#: job's lock past its own next tick.
TIMEOUT = 3

#: Everything a closed, starting, wrong-port or wrong-password OBS raises. ``OBSSDKError``
#: covers the authentication failures, which do not surface as socket errors and used to
#: escape this job into the scheduler's blanket handler -- publishing nothing at all, which
#: a consumer cannot tell from the service being dead.
CONNECTION_ERRORS = (
    ConnectionRefusedError,
    OSError,
    TimeoutError,
    obsws_python.error.OBSSDKError,
)


def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    return scheduler.every().second


def collect(credentials: dict[str, str]) -> dict[str, Any]:
    """Ask OBS for its stream status, connecting afresh each tick.

    The connection is not held between ticks on purpose: OBS is started and stopped by hand
    while this service runs for weeks, so a cached client would have to detect and rebuild a
    dead connection anyway. Connecting costs one loopback round trip and makes *OBS is not
    running* the same code path as *OBS was never running*.
    """
    password = credentials.get("OBS_PASSWORD") or None
    try:
        arguments = {"host": HOST, "port": PORT, "timeout": TIMEOUT}
        if password is not None:
            arguments["password"] = password
        client = obsws_python.ReqClient(**arguments)
        status = client.get_stream_status()
        client.disconnect()
    except CONNECTION_ERRORS:
        return {"streaming": False, "obs": False}
    except AttributeError:
        # The status object's shape is the SDK's, not ours; a version that renames the field
        # would otherwise take the whole job down rather than one reading.
        logger.warning("OBS returned a stream status this version cannot read")
        return {"streaming": False, "obs": True}
    return {"streaming": bool(status.output_active), "obs": True}
