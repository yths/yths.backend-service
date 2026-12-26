"""Publish the connected bluetooth devices and, where the device reports one, its battery
level."""

import logging
from typing import Any

import gi.repository.Gio
import gi.repository.GLib
import schedule

import shared.publish

logger = logging.getLogger(__name__)

STREAM = "bluetooth"
MAXLEN = shared.publish.DEFAULT_MAXLEN
PAYLOAD = (
    'map of `<MAC>` → `{ "capacity": <int> }`, or `"Unknown"` where the device exposes no '
    "battery"
)

DEVICE_INTERFACE = "org.bluez.Device1"
BATTERY_INTERFACE = "org.bluez.Battery1"

#: Built on first use rather than at startup. BlueZ is a system service the session does not
#: control: it can be slow to appear at boot and can be restarted underneath a running
#: service, and a proxy built once at startup would turn either into a permanently empty
#: stream with no way back short of restarting the unit.
_manager: gi.repository.Gio.DBusProxy | None = None


def cadence(scheduler: schedule.Scheduler) -> schedule.Job:
    return scheduler.every().second


def _object_manager() -> gi.repository.Gio.DBusProxy | None:
    """The BlueZ object manager proxy, or ``None`` while the daemon is unreachable."""
    global _manager
    if _manager is None:
        try:
            _manager = gi.repository.Gio.DBusProxy.new_for_bus_sync(
                bus_type=gi.repository.Gio.BusType.SYSTEM,
                name="org.bluez",
                object_path="/",
                interface_name="org.freedesktop.DBus.ObjectManager",
                flags=gi.repository.Gio.DBusProxyFlags.NONE,
                info=None,
                cancellable=None,
            )
        except gi.repository.GLib.Error:
            logger.warning("org.bluez is not reachable on the system bus")
            return None
    return _manager


def collect(credentials: dict[str, str]) -> dict[str, Any]:
    """One entry per connected device, keyed by MAC address.

    A device that exposes no ``Battery1`` interface -- most speakers, and every headset
    before it is paired for audio -- reports ``"Unknown"`` rather than being omitted, so a
    consumer can tell *connected, no battery* from *not connected*.
    """
    manager = _object_manager()
    if manager is None:
        return {}
    try:
        objects = manager.GetManagedObjects()
    except gi.repository.GLib.Error:
        logger.warning("GetManagedObjects failed")
        return {}
    return {
        data[DEVICE_INTERFACE].get("Address", "Unknown"): {
            "capacity": data.get(BATTERY_INTERFACE, {}).get("Percentage", "Unknown")
        }
        for data in objects.values()
        if data.get(DEVICE_INTERFACE, {}).get("Connected", False)
    }
