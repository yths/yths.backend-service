import json
import subprocess
from unittest.mock import patch

from jobs import audio


def _sink(name, description, state="SUSPENDED", mute=False, percent="46%"):
    return {
        "name": name,
        "description": description,
        "state": state,
        "mute": mute,
        "volume": {
            "front-left": {"value_percent": percent},
            "front-right": {"value_percent": percent},
        },
    }


def test_volume_and_mute_come_from_the_default_sink():
    # Not from the first sink, and not from the loudest: the bar shows what the next sound
    # played will do, which is the default sink's setting.
    sinks = [
        _sink("hdmi", "HDMI", percent="0%"),
        _sink("headset", "WH-1000XM3", mute=True, percent="46%"),
    ]
    assert audio.measurement(sinks, "headset") == {
        "muted": True,
        "volume": 46,
        "active_sink": "WH-1000XM3",
    }


def test_volume_is_a_whole_percent():
    # pactl reports "46%"; publishing the string would render as an empty meter.
    assert audio.measurement([_sink("a", "A", percent="46%")], "a")["volume"] == 46


def test_unparseable_volume_falls_back_to_zero():
    assert audio.measurement([_sink("a", "A", percent="loud")], "a")["volume"] == 0


def test_sink_without_volume_falls_back_to_zero():
    sink = {"name": "a", "description": "A", "state": "SUSPENDED", "mute": False}
    assert audio.measurement([sink], "a")["volume"] == 0


def test_running_default_sink_is_the_active_one():
    sinks = [
        _sink("hdmi", "HDMI", state="RUNNING"),
        _sink("headset", "WH-1000XM3", state="RUNNING"),
    ]
    assert audio.measurement(sinks, "headset")["active_sink"] == "WH-1000XM3"


def test_a_running_sink_wins_over_a_silent_default():
    # Audio routed away from the default sink is exactly the case the field exists to show.
    sinks = [_sink("hdmi", "HDMI", state="RUNNING"), _sink("headset", "WH-1000XM3")]
    assert audio.measurement(sinks, "headset")["active_sink"] == "HDMI"


def test_the_default_sink_is_named_while_nothing_plays():
    # Blanking between tracks would make the cell flicker; naming where sound would go is
    # both stable and true.
    sinks = [_sink("hdmi", "HDMI"), _sink("headset", "WH-1000XM3")]
    assert audio.measurement(sinks, "headset")["active_sink"] == "WH-1000XM3"


def test_unknown_default_sink_still_publishes_a_reading():
    # pactl can name a default that has just disappeared. Silence in this stream reads as a
    # dead service, so a conservative reading is published instead.
    assert audio.measurement([], "gone") == {"muted": False, "volume": 0}


def test_active_sink_is_omitted_when_no_sink_has_a_description():
    sinks = [{"name": "a", "state": "RUNNING"}]
    assert "active_sink" not in audio.measurement(sinks, "a")


def test_collect_publishes_a_reading_when_pactl_is_missing():
    with patch("shared.subprocess_safe.run", side_effect=subprocess.SubprocessError):
        assert audio.collect({}) == {"muted": False, "volume": 0}


def test_collect_reads_both_pactl_calls():
    # Two calls, not the four this job used to make: `list sinks` already carries the mute
    # flag and the volume of every sink.
    outputs = [
        subprocess.CompletedProcess([], 0, json.dumps([_sink("headset", "WH-1000XM3")]), ""),
        subprocess.CompletedProcess([], 0, "headset\n", ""),
    ]
    with patch("shared.subprocess_safe.run", side_effect=outputs) as run:
        measurement = audio.collect({})
    assert run.call_count == 2
    assert measurement == {"muted": False, "volume": 46, "active_sink": "WH-1000XM3"}
