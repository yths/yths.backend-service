"""Stands in for PyGObject where it is not installed.

It is built from source against the system's GLib, so uv.lock leaves it out and the dev
container does not have it. No test talks to D-Bus: they only need the import to succeed.
"""

import importlib.util
import sys
import types


class _GLib(types.ModuleType):
    class Error(Exception):
        """What a D-Bus call raises."""


class _Gio(types.ModuleType):
    class DBusProxy:
        """Named in annotations, which Python 3.13 evaluates at import."""


class _Repository(types.ModuleType):
    GLib = _GLib("gi.repository.GLib")
    Gio = _Gio("gi.repository.Gio")


class _Gi(types.ModuleType):
    repository = _Repository("gi.repository")


if importlib.util.find_spec("gi") is None:
    # The parents carry the children as attributes: Python sets those only for what it loads.
    for module in (_Gi("gi"), _Gi.repository, _Repository.GLib, _Repository.Gio):
        sys.modules[module.__name__] = module
