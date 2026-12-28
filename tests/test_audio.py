import json
import subprocess
from typing import Any
from unittest.mock import Mock

import pytest

import jobs
from jobs import audio as audio_job


def sink(
    name: str,
    description: str,
    state: str = "SUSPENDED",
    mute: bool = False,
    percent: str = "46%",
) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "state": state,
        "mute": mute,
        "volume": {
            "front-left": {"value_percent": percent},
            "front-right": {"value_percent": "100%"},
        },
    }


@pytest.fixture
def audio(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock]:
    run = Mock()
    monkeypatch.setattr("jobs.audio.subprocess_safe.run", run)
    return Mock(), run


def result(output: str, returncode: int = 0, stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["pactl"], returncode, output, stderr)


def measurement(redis: Mock) -> dict[str, Any]:
    redis.xadd.assert_called_once()
    args, kwargs = redis.xadd.call_args
    assert args[0] == "audio"
    assert kwargs == {"maxlen": jobs.STREAM_MAXLEN, "approximate": True}
    published: dict[str, Any] = json.loads(args[1]["measurement"])
    return published


@pytest.mark.parametrize("volume", [0, 42, 100, 150])
@pytest.mark.parametrize("muted", [False, True])
def test_audio_reads_first_channel_volume(audio: tuple[Mock, Mock], volume: int, muted: bool) -> None:
    redis, run = audio
    sinks = [sink("hdmi", "HDMI", percent="7%"), sink("speakers", "Speakers", mute=muted, percent=f"{volume}%")]
    run.side_effect = [result(json.dumps(sinks)), result("speakers\n")]

    audio_job.run(redis)

    assert measurement(redis) == {"muted": muted, "volume": volume, "active_sink": "Speakers"}
    # The default sink's mute and volume come out of the listing: two calls, not four.
    assert [call.args[0] for call in run.call_args_list] == [
        ["pactl", "--format=json", "list", "sinks"],
        ["pactl", "get-default-sink"],
    ]


@pytest.mark.parametrize("volume", [None, {}, {"front-left": {"value_percent": "nope%"}}, {"front-left": "46%"}])
def test_audio_invalid_volume_publishes_fallback(
    audio: tuple[Mock, Mock],
    caplog: pytest.LogCaptureFixture,
    volume: object,
) -> None:
    redis, run = audio
    speakers = sink("speakers", "Speakers", mute=True) | {"volume": volume}
    run.side_effect = [result(json.dumps([speakers])), result("speakers\n")]

    audio_job.run(redis)

    assert measurement(redis) == {"muted": True, "volume": 0, "active_sink": "Speakers"}
    assert "audio: " in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("output", ["", "garbage", "{}"])
def test_audio_unparseable_listing_publishes_fallback(
    audio: tuple[Mock, Mock],
    caplog: pytest.LogCaptureFixture,
    output: str,
) -> None:
    redis, run = audio
    run.side_effect = [result(output), result("speakers\n")]

    audio_job.run(redis)

    assert measurement(redis) == {"muted": False, "volume": 0}
    assert "audio: " in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("command", ["list", "default"])
def test_audio_command_failure_reports_stderr(
    audio: tuple[Mock, Mock],
    caplog: pytest.LogCaptureFixture,
    command: str,
) -> None:
    redis, run = audio
    failure = result("", returncode=1, stderr="Failure: No such entity\n")
    run.side_effect = [failure] if command == "list" else [result("[]"), failure]

    audio_job.run(redis)

    assert measurement(redis) == {"muted": False, "volume": 0}
    assert "Failure: No such entity" in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_audio_timeout_publishes_fallback(audio: tuple[Mock, Mock], caplog: pytest.LogCaptureFixture) -> None:
    redis, run = audio
    run.side_effect = subprocess.TimeoutExpired(["pactl"], 5)

    audio_job.run(redis)

    assert measurement(redis) == {"muted": False, "volume": 0}
    assert "audio: " in caplog.text


def test_volume_and_mute_come_from_the_default_sink() -> None:
    # Not from the first sink: the bar shows what the next sound played will do.
    sinks = [sink("hdmi", "HDMI", percent="0%"), sink("headset", "Headset", mute=True)]
    assert audio_job.measure(sinks, "headset") == {"muted": True, "volume": 46, "active_sink": "Headset"}


def test_running_default_sink_is_the_active_one() -> None:
    sinks = [sink("hdmi", "HDMI", state="RUNNING"), sink("headset", "Headset", state="RUNNING")]
    assert audio_job.measure(sinks, "headset")["active_sink"] == "Headset"


def test_a_running_sink_wins_over_a_silent_default() -> None:
    sinks = [sink("hdmi", "HDMI", state="RUNNING"), sink("headset", "Headset")]
    assert audio_job.measure(sinks, "headset")["active_sink"] == "HDMI"


def test_unknown_default_sink_publishes_fallback_without_a_sink() -> None:
    assert audio_job.measure([sink("hdmi", "HDMI")], "gone") == {"muted": False, "volume": 0}


def test_sink_without_description_is_not_named() -> None:
    nameless = sink("hdmi", "")
    assert "active_sink" not in audio_job.measure([nameless], "hdmi")
