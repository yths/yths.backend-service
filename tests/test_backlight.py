import pathlib
from unittest.mock import Mock

import pytest

from jobs import backlight


def _device(root: pathlib.Path, name: str, **files: int) -> None:
    directory = root / name
    directory.mkdir()
    for file, value in files.items():
        (directory / file).write_text(f"{value}\n")


def test_the_hardware_level_is_preferred_over_the_requested_one(tmp_path: pathlib.Path) -> None:
    _device(tmp_path, "intel_backlight", actual_brightness=549, brightness=600, max_brightness=1515)
    assert backlight.read_devices(tmp_path) == {
        "intel_backlight": {"brightness": 549, "max_brightness": 1515},
    }


def test_the_requested_level_stands_in_when_the_driver_has_no_other(tmp_path: pathlib.Path) -> None:
    _device(tmp_path, "acpi_video0", brightness=7, max_brightness=15)
    assert backlight.read_devices(tmp_path) == {
        "acpi_video0": {"brightness": 7, "max_brightness": 15},
    }


# A zero maximum would make every client divide by it.
def test_a_device_without_a_usable_maximum_is_left_out(tmp_path: pathlib.Path) -> None:
    _device(tmp_path, "broken", brightness=3, max_brightness=0)
    _device(tmp_path, "partial", brightness=3)
    assert backlight.read_devices(tmp_path) == {}


def test_a_machine_without_a_backlight_still_publishes(monkeypatch: pytest.MonkeyPatch) -> None:
    published = []
    monkeypatch.setattr(backlight, "read_devices", lambda: (_ for _ in ()).throw(FileNotFoundError("none")))
    monkeypatch.setattr(backlight, "publish", lambda _r, stream, measurement: published.append((stream, measurement)))
    backlight.run(r=Mock())
    assert published == [("backlight", {"devices": {}})]
