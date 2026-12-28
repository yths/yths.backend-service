import json
import subprocess
from typing import Any
from unittest.mock import Mock

import pytest

from jobs import activity

XSET_Q = """Keyboard Control:
  auto repeat:  on    key click percent:  0    LED mask:  00000000
  auto repeat delay:  660    repeat rate:  25
Screen Saver:
  prefer blanking:  yes    allow exposures:  yes
  timeout:  300    cycle:  600
Colors:
  default colormap:  0x20    BlackPixel:  0x0    WhitePixel:  0xffffff
DPMS (Display Power Management Signaling):
  Standby: 600    Suspend: 900    Off: 1200
  DPMS is Enabled
  Monitor is On
"""

TIMEOUTS = {
    "screensaver": {"timeout": 300, "cycle": 600},
    "dpms": {"enabled": True, "standby": 600, "suspend": 900, "off": 1200},
}


class Commands:
    """The programs the job runs: answers by name, and keeps what each was run with."""

    def __init__(self) -> None:
        self.outputs: dict[str, str | Exception] = {
            "systemctl": "DISPLAY=:0\nXAUTHORITY=/home/user/.Xauthority\n",
            "xset": XSET_Q,
            "xprintidle": "61999\n",
        }
        self.environments: dict[str, Any] = {}

    def __call__(self, argv: list[str], timeout: float, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.environments[argv[0]] = kwargs.get("env")
        output = self.outputs[argv[0]]
        if isinstance(output, Exception):
            raise output
        return subprocess.CompletedProcess(argv, 0, output, "")


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch) -> Commands:
    """A machine whose own environment names no display, as a unit started before X has it."""
    for variable in ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setitem(activity._cache, "session", None)
    fake = Commands()
    monkeypatch.setattr("jobs.activity.subprocess_safe.run", fake)
    return fake


def published() -> dict[str, Any]:
    r = Mock()
    activity.refresh_session()
    activity.run(r)
    stream, fields = r.xadd.call_args.args
    assert stream == "activity"
    measurement: dict[str, Any] = json.loads(fields["measurement"])
    return measurement


# xprintidle answers in milliseconds; every duration in the streams is in seconds.
def test_idle_time_is_published_in_seconds_beside_the_timeouts(commands: Commands) -> None:
    assert published() == {"available": True, "idle": 61, **TIMEOUTS}


# The unit starts with the login, before X, so its own environment has no display.
def test_the_display_is_found_after_the_service_has_started(commands: Commands) -> None:
    published()
    assert commands.environments["xprintidle"]["DISPLAY"] == ":0"
    assert commands.environments["xprintidle"]["XAUTHORITY"] == "/home/user/.Xauthority"


def test_a_display_of_the_process_is_enough(commands: Commands, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISPLAY", ":7")
    commands.outputs["systemctl"] = FileNotFoundError("systemctl")
    assert published()["available"] is True
    assert commands.environments["xprintidle"]["DISPLAY"] == ":7"


# Its predecessors ended the whole program here.
def test_without_a_display_the_stream_says_so(commands: Commands) -> None:
    commands.outputs["systemctl"] = "LANG=C\n"
    assert published() == {"available": False, "reason": "no_display"}


# XWayland sets DISPLAY too, and its idle time counts only input to X programs.
@pytest.mark.parametrize("variable", ["WAYLAND_DISPLAY=wayland-0", "XDG_SESSION_TYPE=wayland"])
def test_wayland_is_not_mistaken_for_x(commands: Commands, variable: str) -> None:
    commands.outputs["systemctl"] = f"DISPLAY=:0\n{variable}\n"
    assert published() == {"available": False, "reason": "wayland"}


def test_without_xprintidle_the_stream_says_so(commands: Commands) -> None:
    commands.outputs["xprintidle"] = FileNotFoundError("xprintidle")
    assert published() == {"available": False, "reason": "not_installed"}


@pytest.mark.parametrize("output", ["", "couldn't open display\n", subprocess.TimeoutExpired("xprintidle", 5)])
def test_an_x_server_that_does_not_answer_is_an_error(commands: Commands, output: str | Exception) -> None:
    commands.outputs["xprintidle"] = output
    assert published() == {"available": False, "reason": "error"}


@pytest.mark.parametrize("output", [FileNotFoundError("xset"), subprocess.TimeoutExpired("xset", 5), ""])
def test_idle_time_does_not_need_the_timeouts(commands: Commands, output: str | Exception) -> None:
    commands.outputs["xset"] = output
    assert published() == {"available": True, "idle": 61, "screensaver": None, "dpms": None}


# xset lists the timeouts of a DPMS that is switched off, and then no screen ever goes dark.
def test_dpms_that_is_switched_off_says_so() -> None:
    timeouts = activity.parse_timeouts(XSET_Q.replace("DPMS is Enabled", "DPMS is Disabled"))
    assert timeouts["dpms"] == {**TIMEOUTS["dpms"], "enabled": False}


def test_a_server_without_dpms_still_has_a_screensaver() -> None:
    text = XSET_Q.partition("DPMS (")[0] + "Server does not have the DPMS Extension\n"
    assert activity.parse_timeouts(text) == {**TIMEOUTS, "dpms": None}


# Both jobs start at once: a run that is ahead would say "no display" at every restart.
def test_nothing_is_published_before_the_session_is_known(commands: Commands) -> None:
    r = Mock()
    activity.run(r)
    r.xadd.assert_not_called()


# Every second, so only the one cheap program.
def test_a_run_asks_for_the_idle_time_alone(commands: Commands, monkeypatch: pytest.MonkeyPatch) -> None:
    activity.refresh_session()

    def run(argv: list[str], timeout: float, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "0\n", "")

    calls: list[list[str]] = []
    monkeypatch.setattr("jobs.activity.subprocess_safe.run", run)
    activity.run(Mock())
    assert calls == [["xprintidle"]]
