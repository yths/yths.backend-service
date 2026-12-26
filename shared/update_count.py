"""Count outstanding system package updates for the host distribution."""

import platform
import subprocess

import shared.subprocess_safe


def count_outstanding_updates() -> int:
    """Return the number of pending package updates for this host.

    Handles Arch (``yay -Qua`` plus ``checkupdates``) and Ubuntu (``apt-check``). A
    sub-command that fails contributes 0 rather than failing the count, so a broken AUR
    helper degrades the number instead of emptying the stream. Raises ``OSError`` if
    ``/etc/os-release`` cannot be read, which is the one failure that makes the answer
    meaningless rather than merely incomplete.
    """
    if platform.freedesktop_os_release()["NAME"] == "Ubuntu":
        return _ubuntu()
    return _arch()


def _count_lines(argv: list[str]) -> int:
    """Run ``argv`` and return the number of stdout lines; 0 on subprocess error."""
    try:
        result = shared.subprocess_safe.run(argv, timeout=60)
    except subprocess.SubprocessError:
        return 0
    return len(result.stdout.splitlines())


def _arch() -> int:
    return _count_lines(["yay", "-Qua", "--color", "never"]) + _count_lines(["checkupdates"])


def _ubuntu() -> int:
    try:
        result = shared.subprocess_safe.run(["/usr/lib/update-notifier/apt-check"], timeout=60)
        return int(result.stdout.split(";")[0])
    except (subprocess.SubprocessError, ValueError):
        return 0
