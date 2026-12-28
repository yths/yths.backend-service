"""Battery detail and TLP state for the ``power_supply`` stream.

``tlp-stat -b`` is the usual way to see a battery's health, cycle count and charge
thresholds, but it refuses to run without root and this service runs as the user. Every
figure it prints for a battery comes from ``/sys/class/power_supply/BAT*``, which any user
can read, so that is read here instead. ``tlp-stat -s`` needs no root and is the one TLP
command this uses: it names the active profile, which nothing under ``/sys`` does.
"""

import logging
import pathlib
import re
import shutil
import subprocess
from typing import Any

import redis

import subprocess_safe
from jobs import publish

logger = logging.getLogger(__name__)

POWER_SUPPLY_ROOT = pathlib.Path("/sys/class/power_supply")


def _read(directory: pathlib.Path, name: str) -> str | None:
    try:
        return (directory / name).read_text().strip()
    except OSError:
        return None


def _number(directory: pathlib.Path, name: str) -> int | None:
    value = _read(directory, name)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _energy(directory: pathlib.Path, kind: str) -> float | None:
    """``energy_<kind>`` in Wh. Batteries that report charge (µAh) instead are converted
    at the present voltage, which is what upower does too."""
    energy = _number(directory, f"energy_{kind}")
    if energy is not None:
        return energy / 1e6
    charge = _number(directory, f"charge_{kind}")
    voltage = _number(directory, "voltage_now")
    if charge is not None and voltage:
        return charge * voltage / 1e12
    return None


def _power(directory: pathlib.Path) -> float | None:
    """Present draw in W, unsigned: some drivers report discharge as negative."""
    power = _number(directory, "power_now")
    if power is not None:
        return abs(power) / 1e6
    current = _number(directory, "current_now")
    voltage = _number(directory, "voltage_now")
    if current is not None and voltage:
        return abs(current) * voltage / 1e12
    return None


def read_battery(directory: pathlib.Path) -> dict[str, Any]:
    """One battery's state. ``capacity`` and ``status`` keep the strings the stream has
    always carried; everything else is a number, or ``None`` where the driver has no file."""
    status = _read(directory, "status")
    energy_now = _energy(directory, "now")
    energy_full = _energy(directory, "full")
    energy_design = _energy(directory, "full_design")
    power = _power(directory)
    start = _number(directory, "charge_control_start_threshold")
    end = _number(directory, "charge_control_end_threshold")

    health = None
    if energy_full is not None and energy_design:
        health = round(100 * energy_full / energy_design, 1)

    # Discharging: until empty. Charging: until the end threshold, where the controller
    # stops, rather than until 100 % it will never reach.
    seconds_left = None
    if power and energy_now is not None:
        if status == "Discharging":
            seconds_left = int(3600 * energy_now / power)
        elif status == "Charging" and energy_full is not None:
            target = energy_full * (end if end else 100) / 100
            seconds_left = max(int(3600 * (target - energy_now) / power), 0)

    return {
        "capacity": _read(directory, "capacity"),
        "status": status,
        "energy_now_wh": energy_now,
        "energy_full_wh": energy_full,
        "energy_full_design_wh": energy_design,
        "health": health,
        "cycle_count": _number(directory, "cycle_count"),
        "power_w": power,
        "seconds_left": seconds_left,
        "charge_start_threshold": start,
        "charge_end_threshold": end,
        "technology": _read(directory, "technology"),
        "model": _read(directory, "model_name"),
    }


def read_batteries(root: pathlib.Path = POWER_SUPPLY_ROOT) -> tuple[bool, dict[str, dict[str, Any]]]:
    """``{name: state}`` for every ``BAT*`` under ``root``, and whether the machine is on
    the grid -- that is, no battery is discharging."""
    batteries = {}
    for directory in sorted(root.iterdir()):
        if directory.name.startswith("BAT"):
            batteries[directory.name] = read_battery(directory)
    grid = not any(state["status"] == "Discharging" for state in batteries.values())
    return grid, batteries


_TLP_LINE = re.compile(r"^(?P<key>tlp|TLP profile|Power source)\s*=\s*(?P<value>.+?)\s*$")


def parse_tlp_status(text: str) -> dict[str, Any] | None:
    """``{"enabled", "profile", "power_source"}`` from ``tlp-stat -s``; absent keys are
    ``None``. ``tlp = enabled, last run: ...`` is reduced to its first word."""
    found = {}
    for line in text.splitlines():
        match = _TLP_LINE.match(line)
        if match:
            found[match["key"]] = match["value"]
    if not found:
        return None
    enabled = found.get("tlp")
    return {
        "enabled": None if enabled is None else enabled.split(",")[0].strip() == "enabled",
        "profile": found.get("TLP profile"),
        "power_source": found.get("Power source"),
    }


def read_tlp_status() -> dict[str, Any] | None:
    """TLP's state, or ``None`` when TLP is not installed or ``tlp-stat`` fails."""
    if shutil.which("tlp-stat") is None:
        return None
    try:
        result = subprocess_safe.run(["tlp-stat", "-s"], timeout=10)
    except subprocess.SubprocessError:
        return None
    return parse_tlp_status(result.stdout)


#: The last ``tlp-stat -s`` reading, refreshed by ``refresh_tlp`` once a minute. Kept apart
#: from the 1 Hz ``run`` because spawning tlp-stat every second would cost far more than the
#: profile it reports ever changes.
_cache: dict[str, dict[str, Any] | None] = {"tlp": None}


def refresh_tlp() -> None:
    _cache["tlp"] = read_tlp_status()


def run(r: redis.Redis) -> None:
    try:
        grid, batteries = read_batteries()
    except OSError as error:
        # No /sys/class/power_supply at all, e.g. in a container: report a desktop on mains.
        logger.warning("power_supply: %s", error)
        grid, batteries = True, {}
    publish(r, "power_supply", {"grid": grid, "batteries": batteries, "tlp": _cache["tlp"]})
