import json
import subprocess
from unittest.mock import Mock

import pytest

import monitor
import power_status

TLP_STAT_S = """--- TLP 1.11.0 --------------------------------------------

+++ TLP Status
tlp            = enabled, last run: 11:31:21 AM, 10211 sec(s) ago
tlp-rdw        = not installed
TLP profile    = performance/PRF
Power source   = AC
"""


def battery(root, name, **files):
    directory = root / name
    directory.mkdir(parents=True)
    for key, value in files.items():
        (directory / key).write_text(f"{value}\n")
    return directory


THINKPAD = {
    "status": "Discharging", "capacity": "84",
    "energy_now": 19830000, "energy_full": 23470000, "energy_full_design": 23370000,
    "power_now": 9915000, "voltage_now": 12259000, "cycle_count": 4,
    "charge_control_start_threshold": 15, "charge_control_end_threshold": 85,
    "technology": "Li-poly", "model_name": "01AV420",
}


def test_a_discharging_battery_reports_health_draw_and_time_left(tmp_path):
    state = power_status.read_battery(battery(tmp_path, "BAT0", **THINKPAD))
    assert state["capacity"] == "84" and state["status"] == "Discharging"
    assert state["energy_now_wh"] == pytest.approx(19.83)
    assert state["health"] == pytest.approx(100.4)
    assert state["power_w"] == pytest.approx(9.915)
    assert state["seconds_left"] == 7200
    assert (state["charge_start_threshold"], state["charge_end_threshold"]) == (15, 85)
    assert state["cycle_count"] == 4


def test_charging_counts_down_to_the_end_threshold_not_to_full(tmp_path):
    files = dict(THINKPAD, status="Charging", energy_now=10000000, power_now=10000000,
                 energy_full=20000000, charge_control_end_threshold=80)
    state = power_status.read_battery(battery(tmp_path, "BAT0", **files))
    assert state["seconds_left"] == 2160  # (16 Wh - 10 Wh) / 10 W


def test_charge_reporting_batteries_are_converted_to_energy(tmp_path):
    state = power_status.read_battery(battery(
        tmp_path, "BAT0", status="Discharging", capacity="50", voltage_now=10000000,
        charge_now=2000000, charge_full=4000000, charge_full_design=5000000,
        current_now=-1000000,
    ))
    assert state["energy_now_wh"] == pytest.approx(20.0)
    assert state["health"] == pytest.approx(80.0)
    assert state["power_w"] == pytest.approx(10.0)


def test_missing_files_are_none_not_errors(tmp_path):
    state = power_status.read_battery(battery(tmp_path, "BAT0", status="Full", capacity="100"))
    assert state["health"] is None and state["cycle_count"] is None
    assert state["seconds_left"] is None


def test_only_batteries_count_and_any_discharging_one_leaves_the_grid(tmp_path):
    battery(tmp_path, "AC", online=1)
    battery(tmp_path, "BAT0", status="Not charging", capacity="84")
    battery(tmp_path, "BAT1", status="Discharging", capacity="85")
    grid, batteries = power_status.read_batteries(str(tmp_path))
    assert sorted(batteries) == ["BAT0", "BAT1"]
    assert grid is False


def test_tlp_status_is_parsed():
    assert power_status.parse_tlp_status(TLP_STAT_S) == {
        "enabled": True, "profile": "performance/PRF", "power_source": "AC",
    }


def test_unrelated_output_is_no_tlp_status():
    assert power_status.parse_tlp_status("Error: missing root privilege.\n") is None


def test_no_tlp_installed_is_none(monkeypatch):
    monkeypatch.setattr(power_status.shutil, "which", lambda _name: None)
    assert power_status.read_tlp_status() is None


def test_a_failing_tlp_stat_is_none(monkeypatch):
    monkeypatch.setattr(power_status.shutil, "which", lambda _name: "/usr/bin/tlp-stat")

    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("tlp-stat", 10)
    monkeypatch.setattr(power_status.subprocess_safe, "run", timeout)
    assert power_status.read_tlp_status() is None


def test_the_stream_carries_batteries_and_the_cached_tlp_status(monkeypatch):
    monkeypatch.setattr(power_status, "read_batteries",
                        lambda: (True, {"BAT0": {"capacity": "84", "status": "Full"}}))
    monkeypatch.setattr(monitor, "_tlp_status", {"profile": "performance/PRF"})
    r = Mock()
    monitor.job_powersupply(r)
    args, kwargs = r.xadd.call_args
    assert args[0] == "power_supply"
    assert json.loads(args[1]["measurement"]) == {
        "grid": True,
        "batteries": {"BAT0": {"capacity": "84", "status": "Full"}},
        "tlp": {"profile": "performance/PRF"},
    }

