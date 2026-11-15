"""Count outstanding system package updates for the host distribution."""
import platform
import subprocess

import subprocess_safe


def count_outstanding_updates() -> int:
    """Return the number of pending package updates for this host.

    Handles Arch (yay -Qua + checkupdates) and Ubuntu (apt-check).
    Individual sub-commands that fail, or are not installed, contribute 0 to
    the total. Raises OSError if /etc/os-release cannot be read.
    """
    if platform.freedesktop_os_release().get("NAME") == "Ubuntu":
        return _ubuntu()
    return _arch()


def _count_lines(argv: list[str]) -> int:
    """Run argv and return the number of stdout lines; 0 if it fails or is not installed."""
    try:
        result = subprocess_safe.run(argv, timeout=60)
    except (OSError, subprocess.SubprocessError):
        # OSError: the command is missing -- yay on a machine without the AUR helper must
        # not zero out the count checkupdates just produced.
        return 0
    return len(result.stdout.splitlines())


def _arch() -> int:
    return (
        _count_lines(["yay", "-Qua", "--color", "never"])
        + _count_lines(["checkupdates"])
    )


def _ubuntu() -> int:
    try:
        result = subprocess_safe.run(
            ["/usr/lib/update-notifier/apt-check"], timeout=60,
        )
        # apt-check prints "<updates>;<security updates>" to stderr, not stdout.
        return int((result.stderr or result.stdout).split(";")[0])
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0
