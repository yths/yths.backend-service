import json
import logging
from typing import Any
from unittest.mock import Mock

import obsws_python.error
import pytest

from jobs import broadcast


@pytest.fixture(autouse=True)
def _fresh_error_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(broadcast._last_error, "message", None)


def published(r: Mock) -> dict[str, Any]:
    args, _kwargs = r.xadd.call_args
    assert args[0] == "broadcast"
    measurement: dict[str, Any] = json.loads(args[1]["measurement"])
    return measurement


# The stream is named for what it carries; dot-files' broadcast widget reads "broadcast".
def test_a_live_obs_is_published_as_broadcast(monkeypatch: pytest.MonkeyPatch) -> None:
    client = Mock()
    client.get_stream_status.return_value = Mock(output_active=True)
    monkeypatch.setattr("jobs.broadcast.obsws_python.ReqClient", lambda **_kwargs: client)
    r = Mock()
    broadcast.run(r)
    assert published(r) == {"streaming": True, "obs": True}
    client.disconnect.assert_called_once()


# A request failing after the connection opened used to skip disconnect() and leak the
# socket, once a second.
def test_the_connection_is_closed_when_the_request_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    client = Mock()
    client.get_stream_status.side_effect = obsws_python.error.OBSSDKRequestError("GetStreamStatus", 500, "")
    monkeypatch.setattr("jobs.broadcast.obsws_python.ReqClient", lambda **_kwargs: client)
    r = Mock()
    broadcast.run(r)
    assert published(r) == {"streaming": False, "obs": False}
    client.disconnect.assert_called_once()


# A wrong OBS_PASSWORD raised out of the job and logged a traceback every second.
def test_a_refusal_is_logged_once_not_every_tick(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def refuse(**_kwargs: object) -> None:
        raise obsws_python.error.OBSSDKError("authentication failed")

    monkeypatch.setattr("jobs.broadcast.obsws_python.ReqClient", refuse)
    with caplog.at_level(logging.WARNING, logger="jobs.broadcast"):
        for _ in range(3):
            broadcast.run(Mock())
    assert caplog.text.count("authentication failed") == 1


def test_obs_closed_is_quiet_and_reported_as_not_running(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def refused(**_kwargs: object) -> None:
        raise ConnectionRefusedError

    monkeypatch.setattr("jobs.broadcast.obsws_python.ReqClient", refused)
    r = Mock()
    with caplog.at_level(logging.WARNING):
        broadcast.run(r)
    assert published(r) == {"streaming": False, "obs": False}
    assert not caplog.text
