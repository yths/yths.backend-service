"""Count outstanding system package updates for the host distribution.

The distribution is read from /etc/os-release and counted with its own package manager:

    Arch and its derivatives      yay -Qua and checkupdates, added up
    Debian, Ubuntu and theirs     apt-check where it is installed, else a simulated apt-get
    Fedora, RHEL and theirs       dnf repoquery --upgrades, dnf 4 and dnf 5 alike

Every command runs as the user and changes nothing. apt counts against the package lists as
root last refreshed them; the others ask the repositories what they offer now.
"""

import platform
import subprocess
from collections.abc import Callable

import subprocess_safe

APT_CHECK = "/usr/lib/update-notifier/apt-check"


class UncountableError(Exception):
    """The updates cannot be counted here, which is not the same as there being none.

    Either the distribution is one this module has no command for, or none of its commands
    could be run. Callers publish that the count is unknown rather than 0.
    """


def count_outstanding_updates() -> int:
    """Return the number of pending package updates for this host.

    Raises ``UncountableError`` where they cannot be counted, and ``OSError`` if
    /etc/os-release cannot be read.
    """
    release = platform.freedesktop_os_release()
    # ID_LIKE names what a derivative is built on: "arch" for Manjaro, "ubuntu debian" for
    # Mint, "rhel centos fedora" for Rocky.
    for name in (release.get("ID", ""), *release.get("ID_LIKE", "").split()):
        counter = FAMILIES.get(name)
        if counter is not None:
            return counter()
    raise UncountableError(f"no package manager known for {release.get('ID') or 'this distribution'}")


def _count_lines(argv: list[str], prefix: str = "") -> int | None:
    """Run argv and count the stdout lines starting with prefix; None if it could not run."""
    try:
        result = subprocess_safe.run(argv, timeout=60)
    except (OSError, subprocess.SubprocessError):
        # OSError: the command is missing -- yay on a machine without the AUR helper must
        # not zero out the count checkupdates just produced.
        return None
    return sum(1 for line in result.stdout.splitlines() if line.startswith(prefix))


def _total(counts: list[int | None]) -> int:
    """The sum of the commands that ran. A command that did not run counts as 0 beside one
    that did; where none ran there is no count at all."""
    ran = [count for count in counts if count is not None]
    if not ran:
        raise UncountableError("none of the distribution's update commands could be run")
    return sum(ran)


def _arch() -> int:
    return _total(
        [
            _count_lines(["yay", "-Qua", "--color", "never"]),
            _count_lines(["checkupdates"]),
        ]
    )


def _apt_check() -> int | None:
    """What apt-check counts, or None where it is not installed or says something else."""
    try:
        result = subprocess_safe.run([APT_CHECK], timeout=60)
        # apt-check prints "<updates>;<security updates>" to stderr, not stdout.
        return int((result.stderr or result.stdout).split(";")[0])
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _debian() -> int:
    # apt-check ships with Ubuntu's update-notifier-common; Debian itself does not have it.
    count = _apt_check()
    if count is not None:
        return count
    # A simulation needs neither root nor the lock, and prints one "Inst <package> ..." line
    # per package an upgrade would install.
    return _total([_count_lines(["apt-get", "--simulate", "dist-upgrade"], prefix="Inst ")])


def _fedora() -> int:
    # One line per package a repository has a newer version of. Without the limit dnf 4
    # lists every newer version there is, and a package two releases behind counts twice.
    return _total([_count_lines(["dnf", "--quiet", "repoquery", "--upgrades", "--latest-limit=1"])])


FAMILIES: dict[str, Callable[[], int]] = {
    "arch": _arch,
    "debian": _debian,
    "ubuntu": _debian,
    "fedora": _fedora,
    "rhel": _fedora,
}
