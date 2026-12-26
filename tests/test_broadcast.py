from unittest.mock import patch

import obsws_python.error

from jobs import broadcast


class _Status:
    def __init__(self, output_active):
        self.output_active = output_active


def _client(output_active):
    """A stand-in for obsws_python.ReqClient that answers one request."""
    return type(
        "Client",
        (),
        {
            "get_stream_status": lambda self: _Status(output_active),
            "disconnect": lambda self: None,
        },
    )()


def test_reports_a_live_broadcast():
    with patch("jobs.broadcast.obsws_python.ReqClient", return_value=_client(True)):
        assert broadcast.collect({}) == {"streaming": True, "obs": True}


def test_reports_obs_running_but_idle():
    with patch("jobs.broadcast.obsws_python.ReqClient", return_value=_client(False)):
        assert broadcast.collect({}) == {"streaming": False, "obs": True}


def test_a_closed_obs_is_not_an_error():
    with patch("jobs.broadcast.obsws_python.ReqClient", side_effect=ConnectionRefusedError):
        assert broadcast.collect({}) == {"streaming": False, "obs": False}


def test_a_rejected_password_does_not_escape_the_job():
    # An authentication failure raises OBSSDKError, which is not a socket error: it used to
    # escape into the scheduler's blanket handler, so the stream was never written at all and
    # the consumer could not tell a wrong password from a dead service.
    with patch(
        "jobs.broadcast.obsws_python.ReqClient",
        side_effect=obsws_python.error.OBSSDKError("authentication failed"),
    ):
        assert broadcast.collect({"OBS_PASSWORD": "wrong"}) == {"streaming": False, "obs": False}


def test_the_password_is_only_sent_when_one_is_configured():
    # Passing password=None is not the same as omitting it; OBS with authentication off
    # rejects a client that offers one.
    with patch(
        "jobs.broadcast.obsws_python.ReqClient", return_value=_client(False)
    ) as request_client:
        broadcast.collect({"OBS_PASSWORD": ""})
    assert "password" not in request_client.call_args.kwargs
