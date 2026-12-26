"""Whether OBS is running and live, via the OBS WebSocket.

Published as ``broadcast`` rather than ``stream``: the payload is the state of a broadcast,
and ``stream`` already names the Redis transport every entry travels on. Clients that still
read ``stream`` can clear the stale key with ``redis-cli -n 1 DEL stream``.
"""

import contextlib
import logging
import os

import obsws_python
import obsws_python.error
import redis
import websocket

from jobs import publish

logger = logging.getLogger(__name__)
# obsws_python logs every refused connection at ERROR; with OBS closed that is once a second.
logging.getLogger("obsws_python").setLevel(logging.CRITICAL)

HOST = os.environ.get("BACKEND_OBS_HOST", "localhost")
PORT = int(os.environ.get("BACKEND_OBS_PORT", "4455"))

#: The last refusal logged, so a persistent misconfiguration is reported once.
_last_error: dict[str, str | None] = {"message": None}


def run(r: redis.Redis, password: str | None = None, host: str = HOST, port: int = PORT) -> None:
    obs_running = False
    streaming = False
    client = None
    try:
        # The connection is made per tick, so OBS starting, stopping or changing its password
        # is picked up on the next one without restarting the service.
        client = obsws_python.ReqClient(host=host, port=port, password=password or "", timeout=3)
        streaming = bool(client.get_stream_status().output_active)
        obs_running = True
    except (ConnectionRefusedError, OSError, TimeoutError):
        # OBS is closed: the ordinary case, and not worth a log line every second.
        _last_error["message"] = None
    except (obsws_python.error.OBSSDKError, websocket.WebSocketException) as error:
        # OBS is up but refused us -- usually a wrong OBS_PASSWORD. Said once, not per tick.
        message = f"{type(error).__name__}: {error}"
        if message != _last_error["message"]:
            logger.warning("broadcast: OBS WebSocket refused the connection: %s", message)
        _last_error["message"] = message
    finally:
        if client is not None:
            with contextlib.suppress(Exception):
                client.disconnect()
    publish(r, "broadcast", {"streaming": streaming, "obs": obs_running})
