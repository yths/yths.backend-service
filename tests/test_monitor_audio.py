import json
import subprocess
from unittest.mock import Mock

import pytest

import monitor


@pytest.fixture
def audio(monkeypatch):
    run = Mock()
    monkeypatch.setattr(monitor.subprocess_safe, "run", run)
    monkeypatch.setattr(monitor, "_detect_active_sink", lambda: "Speakers")
    return Mock(), run


def result(output, returncode=0, stderr=""):
    return subprocess.CompletedProcess(["pactl"], returncode, output, stderr)


def measurement(redis):
    redis.xadd.assert_called_once()
    args, kwargs = redis.xadd.call_args
    assert args[0] == "audio"
    assert kwargs == {"maxlen": monitor.STREAM_MAXLEN, "approximate": True}
    return json.loads(args[1]["measurement"])


@pytest.mark.parametrize("volume", [0, 42, 100, 150])
@pytest.mark.parametrize("muted", [False, True])
def test_audio_reads_first_channel_volume(audio, volume, muted):
    redis, run = audio
    run.side_effect = [
        result(f"Mute: {'yes' if muted else 'no'}\n"),
        result(
            f"Volume: front-left: 65536 / {volume}% / 0.00 dB, "
            "front-right: 65536 / 100% / 0.00 dB\n"
        ),
    ]

    monitor.job_audio(redis)

    assert measurement(redis) == {
        "muted": muted, "volume": volume, "active_sink": "Speakers",
    }
    assert run.call_args.args[0] == [
        "pactl", "get-sink-volume", "@DEFAULT_SINK@",
    ]


@pytest.mark.parametrize("output", ["", "garbage", "Volume: 65536 / nope% / 0 dB"])
def test_audio_invalid_volume_publishes_fallback(audio, caplog, output):
    redis, run = audio
    run.side_effect = [result("Mute: yes\n"), result(output)]

    monitor.job_audio(redis)

    assert measurement(redis) == {
        "muted": True, "volume": 0, "active_sink": "Speakers",
    }
    assert "job_audio failed" in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("command", ["mute", "volume"])
def test_audio_command_failure_reports_stderr(audio, caplog, command):
    redis, run = audio
    failure = result("", returncode=1, stderr="Failure: No such entity\n")
    run.side_effect = (
        [failure] if command == "mute" else [result("Mute: yes\n"), failure]
    )

    monitor.job_audio(redis)

    assert measurement(redis) == {
        "muted": command == "volume", "volume": 0, "active_sink": "Speakers",
    }
    assert "Failure: No such entity" in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_audio_timeout_publishes_fallback(audio, caplog):
    redis, run = audio
    run.side_effect = subprocess.TimeoutExpired(["pactl"], 5)

    monitor.job_audio(redis)

    assert measurement(redis) == {
        "muted": False, "volume": 0, "active_sink": "Speakers",
    }
    assert "job_audio failed" in caplog.text