"""As much of Gio as this service uses."""

from enum import Enum, Flag
from typing import Any

class BusType(Enum):
    SYSTEM = 1

class DBusProxyFlags(Flag):
    NONE = 0

class DBusProxy:
    @classmethod
    def new_for_bus_sync(
        cls,
        bus_type: BusType,
        flags: DBusProxyFlags,
        info: None,
        name: str,
        object_path: str,
        interface_name: str,
        cancellable: None,
    ) -> DBusProxy: ...
    # The methods of the D-Bus interface, looked up by name at run time.
    def __getattr__(self, name: str) -> Any: ...
