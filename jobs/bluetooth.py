"""Connected Bluetooth devices, their names and their battery level, from BlueZ over the system D-Bus."""

from typing import Any

import gi.repository.Gio
import gi.repository.GLib
import redis

from jobs import publish


def connect() -> gi.repository.Gio.DBusProxy:
    """A proxy for BlueZ's object manager, which lists every adapter and device."""
    return gi.repository.Gio.DBusProxy.new_for_bus_sync(
        bus_type=gi.repository.Gio.BusType.SYSTEM,
        name="org.bluez",
        object_path="/",
        interface_name="org.freedesktop.DBus.ObjectManager",
        flags=gi.repository.Gio.DBusProxyFlags.NONE,
        info=None,
        cancellable=None,
    )


def measure(objects: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    """``{<MAC>: {"name": <str>, "capacity": <int or "Unknown">}}`` for every connected device.

    The name is BlueZ's alias: the one its owner gave the device, else the device's own."""
    devices = {}
    for interfaces in objects.values():
        device = interfaces.get("org.bluez.Device1", {})
        if device.get("Connected", False):
            capacity = interfaces.get("org.bluez.Battery1", {}).get("Percentage", "Unknown")
            devices[device.get("Address", "Unknown")] = {"name": device.get("Alias", "Unknown"), "capacity": capacity}
    return devices


def run(r: redis.Redis, manager: gi.repository.Gio.DBusProxy) -> None:
    try:
        objects = manager.GetManagedObjects()
    except gi.repository.GLib.Error:
        # BlueZ not running, or the adapter is gone: publish "nothing connected".
        objects = {}
    publish(r, "bluetooth", measure(objects))
