import json
import subprocess
from typing import Any
from unittest.mock import Mock

import pytest

import jobs
from jobs import audio as audio_job


@pytest.fixture
def audio(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock]:
    run = Mock()
    monkeypatch.setattr(audio_job.subprocess_safe, "run", run)
    monkeypatch.setattr(audio_job, "_detect_active_sink", lambda: "Speakers")
    return Mock(), run


def result(output: str, returncode: int = 0, stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["pactl"], returncode, output, stderr)


def measurement(redis: Mock) -> dict[str, Any]:
    redis.xadd.assert_called_once()
    args, kwargs = redis.xadd.call_args
    assert args[0] == "audio"
    assert kwargs == {"maxlen": jobs.STREAM_MAXLEN, "approximate": True}
    return json.loads(args[1]["measurement"])


@pytest.mark.parametrize("volume", [0, 42, 100, 150])
@pytest.mark.parametrize("muted", [False, True])
def test_audio_reads_first_channel_volume(audio: tuple[Mock, Mock], volume: int, muted: bool) -> None:
    redis, run = audio
    run.side_effect = [
        result(f"Mute: {'yes' if muted else 'no'}\n"),
        result(
            f"Volume: front-left: 65536 / {volume}% / 0.00 dB, "
            "front-right: 65536 / 100% / 0.00 dB\n"
        ),
    ]

    audio_job.run(redis)

    assert measurement(redis) == {
        "muted": muted, "volume": volume, "active_sink": "Speakers",
    }
    assert run.call_args.args[0] == [
        "pactl", "get-sink-volume", "@DEFAULT_SINK@",
    ]


@pytest.mark.parametrize("output", ["", "garbage", "Volume: 65536 / nope% / 0 dB"])
def test_audio_invalid_volume_publishes_fallback(
    audio: tuple[Mock, Mock], caplog: pytest.LogCaptureFixture, output: str,
) -> None:
    redis, run = audio
    run.side_effect = [result("Mute: yes\n"), result(output)]

    audio_job.run(redis)

    assert measurement(redis) == {
        "muted": True, "volume": 0, "active_sink": "Speakers",
    }
    assert "audio: " in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("command", ["mute", "volume"])
def test_audio_command_failure_reports_stderr(
    audio: tuple[Mock, Mock], caplog: pytest.LogCaptureFixture, command: str,
) -> None:
    redis, run = audio
    failure = result("", returncode=1, stderr="Failure: No such entity\n")
    run.side_effect = (
        [failure] if command == "mute" else [result("Mute: yes\n"), failure]
    )

    audio_job.run(redis)

    assert measurement(redis) == {
        "muted": command == "volume", "volume": 0, "active_sink": "Speakers",
    }
    assert "Failure: No such entity" in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_audio_timeout_publishes_fallback(audio: tuple[Mock, Mock], caplog: pytest.LogCaptureFixture) -> None:
    redis, run = audio
    run.side_effect = subprocess.TimeoutExpired(["pactl"], 5)

    audio_job.run(redis)

    assert measurement(redis) == {
        "muted": False, "volume": 0, "active_sink": "Speakers",
    }
    assert "audio: " in caplog.text
