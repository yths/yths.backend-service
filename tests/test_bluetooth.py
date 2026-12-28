from typing import Any

from jobs import bluetooth


def test_only_connected_devices_are_published_with_their_name_and_battery() -> None:
    objects: dict[str, dict[str, dict[str, Any]]] = {
        "/org/bluez/hci0": {"org.bluez.Adapter1": {"Address": "00:00:00:00:00:00"}},
        "/org/bluez/hci0/dev_A": {
            "org.bluez.Device1": {"Address": "AA:AA", "Alias": "Headphones", "Connected": True},
            "org.bluez.Battery1": {"Percentage": 80},
        },
        "/org/bluez/hci0/dev_B": {"org.bluez.Device1": {"Address": "BB:BB", "Connected": True}},
        "/org/bluez/hci0/dev_C": {"org.bluez.Device1": {"Address": "CC:CC", "Connected": False}},
    }
    assert bluetooth.measure(objects) == {
        "AA:AA": {"name": "Headphones", "capacity": 80},
        "BB:BB": {"name": "Unknown", "capacity": "Unknown"},
    }
