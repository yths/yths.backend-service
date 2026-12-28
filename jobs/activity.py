"""How long nobody has touched the machine, and when its screen goes dark, for X11 sessions.

``xprintidle`` says how long ago the last input was, and ``xset q`` after how long the
screensaver and the monitor's power saving (DPMS) set in. Wayland has neither: XWayland
answers both, but counts only the input that reaches X programs, so a Wayland session is
reported as one and not measured.

The service starts with the login and usually before X, so the display is not in its own
environment. It is asked of the user's systemd, which the session tells once X is up.
"""

import os
import re
import subprocess
from typing import Any

import redis

import subprocess_safe
from jobs import publish

#: What says which display there is, and lets a program connect to it.
SESSION_VARIABLES = ("DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE")

_SCREENSAVER = re.compile(r"^\s*timeout:\s*(\d+)\s+cycle:\s*(\d+)", re.MULTILINE)
_DPMS = re.compile(r"^\s*Standby:\s*(\d+)\s+Suspend:\s*(\d+)\s+Off:\s*(\d+)", re.MULTILINE)


def session_environment() -> dict[str, str]:
    """This process's environment, with the display the user's systemd knows of now."""
    environment = dict(os.environ)
    try:
        output = subprocess_safe.run(["systemctl", "--user", "show-environment"], timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return environment
    for line in output.splitlines():
        name, _, value = line.partition("=")
        if name in SESSION_VARIABLES:
            environment[name] = value
    return environment


def parse_timeouts(text: str) -> dict[str, Any]:
    """``screensaver`` and ``dpms`` from ``xset q``, in seconds; ``None`` where it lists none."""
    screensaver = _SCREENSAVER.search(text)
    dpms = _DPMS.search(text)
    return {
        "screensaver": screensaver and {"timeout": int(screensaver[1]), "cycle": int(screensaver[2])},
        # The times are listed while DPMS is off as well, when they mean nothing.
        "dpms": dpms
        and {
            "enabled": "DPMS is Enabled" in text,
            "standby": int(dpms[1]),
            "suspend": int(dpms[2]),
            "off": int(dpms[3]),
        },
    }


def read_timeouts(environment: dict[str, str]) -> dict[str, Any]:
    try:
        text = subprocess_safe.run(["xset", "q"], timeout=5, env=environment).stdout
    except (OSError, subprocess.SubprocessError):
        text = ""
    return parse_timeouts(text)


#: The environment to reach the display with, and its timeouts. Refreshed once a minute, apart
#: from the 1 Hz ``run``: neither changes often enough to spawn two more programs a second.
#: ``None`` until the first refresh.
_cache: dict[str, tuple[dict[str, str], dict[str, Any]] | None] = {"session": None}


def refresh_session() -> None:
    environment = session_environment()
    timeouts = read_timeouts(environment) if _unmeasurable(environment) is None else {}
    _cache["session"] = environment, timeouts


def _unmeasurable(environment: dict[str, str]) -> str | None:
    """Why there is no idle time to be had in this session; ``None`` where there is."""
    if environment.get("WAYLAND_DISPLAY") or environment.get("XDG_SESSION_TYPE") == "wayland":
        return "wayland"
    return None if environment.get("DISPLAY") else "no_display"


def measure(environment: dict[str, str], timeouts: dict[str, Any]) -> dict[str, Any]:
    """The ``activity`` payload."""
    reason = _unmeasurable(environment)
    if reason is None:
        try:
            idle_ms = int(subprocess_safe.run(["xprintidle"], timeout=5, env=environment).stdout)
        except FileNotFoundError:
            reason = "not_installed"
        except (OSError, subprocess.SubprocessError, ValueError):
            reason = "error"
        else:
            return {"available": True, "idle": idle_ms // 1000, **timeouts}
    return {"available": False, "reason": reason}


def run(r: redis.Redis) -> None:
    session = _cache["session"]
    if session is not None:
        publish(r, "activity", measure(*session))
