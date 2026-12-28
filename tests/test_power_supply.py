import json
import pathlib
import subprocess
from typing import Never
from unittest.mock import Mock

import pytest

from jobs import power_supply

TLP_STAT_S = """--- TLP 1.11.0 --------------------------------------------

+++ TLP Status
tlp            = enabled, last run: 11:31:21 AM, 10211 sec(s) ago
tlp-rdw        = not installed
TLP profile    = performance/PRF
Power source   = AC
"""


def battery(root: pathlib.Path, name: str, **files: object) -> pathlib.Path:
    directory = root / name
    directory.mkdir(parents=True)
    for key, value in files.items():
        (directory / key).write_text(f"{value}\n")
    return directory


THINKPAD = {
    "status": "Discharging",
    "capacity": "84",
    "energy_now": 19830000,
    "energy_full": 23470000,
    "energy_full_design": 23370000,
    "power_now": 9915000,
    "voltage_now": 12259000,
    "cycle_count": 4,
    "charge_control_start_threshold": 15,
    "charge_control_end_threshold": 85,
    "technology": "Li-poly",
    "model_name": "01AV420",
}


def test_a_discharging_battery_reports_health_draw_and_time_left(tmp_path: pathlib.Path) -> None:
    state = power_supply.read_battery(battery(tmp_path, "BAT0", **THINKPAD))
    assert state["capacity"] == "84" and state["status"] == "Discharging"
    assert state["energy_now_wh"] == pytest.approx(19.83)
    assert state["health"] == pytest.approx(100.4)
    assert state["power_w"] == pytest.approx(9.915)
    assert state["seconds_left"] == 7200
    assert (state["charge_start_threshold"], state["charge_end_threshold"]) == (15, 85)
    assert state["cycle_count"] == 4


def test_charging_counts_down_to_the_end_threshold_not_to_full(tmp_path: pathlib.Path) -> None:
    files = dict(
        THINKPAD,
        status="Charging",
        energy_now=10000000,
        power_now=10000000,
        energy_full=20000000,
        charge_control_end_threshold=80,
    )
    state = power_supply.read_battery(battery(tmp_path, "BAT0", **files))
    assert state["seconds_left"] == 2160  # (16 Wh - 10 Wh) / 10 W


def test_charge_reporting_batteries_are_converted_to_energy(tmp_path: pathlib.Path) -> None:
    state = power_supply.read_battery(
        battery(
            tmp_path,
            "BAT0",
            status="Discharging",
            capacity="50",
            voltage_now=10000000,
            charge_now=2000000,
            charge_full=4000000,
            charge_full_design=5000000,
            current_now=-1000000,
        )
    )
    assert state["energy_now_wh"] == pytest.approx(20.0)
    assert state["health"] == pytest.approx(80.0)
    assert state["power_w"] == pytest.approx(10.0)


def test_missing_files_are_none_not_errors(tmp_path: pathlib.Path) -> None:
    state = power_supply.read_battery(battery(tmp_path, "BAT0", status="Full", capacity="100"))
    assert state["health"] is None and state["cycle_count"] is None
    assert state["seconds_left"] is None


def test_only_batteries_count_and_any_discharging_one_leaves_the_grid(tmp_path: pathlib.Path) -> None:
    battery(tmp_path, "AC", online=1)
    battery(tmp_path, "BAT0", status="Not charging", capacity="84")
    battery(tmp_path, "BAT1", status="Discharging", capacity="85")
    grid, batteries = power_supply.read_batteries(tmp_path)
    assert sorted(batteries) == ["BAT0", "BAT1"]
    assert grid is False


def test_tlp_status_is_parsed() -> None:
    assert power_supply.parse_tlp_status(TLP_STAT_S) == {
        "enabled": True,
        "profile": "performance/PRF",
        "power_source": "AC",
    }


def test_unrelated_output_is_no_tlp_status() -> None:
    assert power_supply.parse_tlp_status("Error: missing root privilege.\n") is None


def test_no_tlp_installed_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jobs.power_supply.shutil.which", lambda _name: None)
    assert power_supply.read_tlp_status() is None


def test_a_failing_tlp_stat_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jobs.power_supply.shutil.which", lambda _name: "/usr/bin/tlp-stat")

    def timeout(*_args: object, **_kwargs: object) -> Never:
        raise subprocess.TimeoutExpired("tlp-stat", 10)

    monkeypatch.setattr("jobs.power_supply.subprocess_safe.run", timeout)
    assert power_supply.read_tlp_status() is None


def test_the_stream_carries_batteries_and_the_cached_tlp_status(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(power_supply, "read_batteries", lambda: (True, {"BAT0": {"capacity": "84", "status": "Full"}}))
    monkeypatch.setitem(power_supply._cache, "tlp", {"profile": "performance/PRF"})
    r = Mock()
    power_supply.run(r)
    args, _kwargs = r.xadd.call_args
    assert args[0] == "power_supply"
    assert json.loads(args[1]["measurement"]) == {
        "grid": True,
        "batteries": {"BAT0": {"capacity": "84", "status": "Full"}},
        "tlp": {"profile": "performance/PRF"},
    }
