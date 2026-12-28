import subprocess
from unittest.mock import patch

import pytest

import update_count


class _FakeProc:
    def __init__(self, stdout: str = "", returncode: int = 0) -> None:
        self.stdout = stdout
        self.stderr = ""
        self.returncode = returncode


def test_count_lines_returns_line_count() -> None:
    with patch("update_count.subprocess_safe.run", return_value=_FakeProc("a\nb\nc\n")):
        assert update_count._count_lines(["x"]) == 3


def test_count_lines_handles_no_trailing_newline() -> None:
    with patch("update_count.subprocess_safe.run", return_value=_FakeProc("a\nb")):
        assert update_count._count_lines(["x"]) == 2


def test_count_lines_handles_empty_output() -> None:
    with patch("update_count.subprocess_safe.run", return_value=_FakeProc("")):
        assert update_count._count_lines(["x"]) == 0


# A command that could not run has counted nothing, which is not a count of nothing.
@pytest.mark.parametrize(
    "error", [subprocess.SubprocessError, subprocess.TimeoutExpired(cmd="x", timeout=1), FileNotFoundError("x")]
)
def test_a_command_that_could_not_run_has_no_count(error: Exception) -> None:
    with patch("update_count.subprocess_safe.run", side_effect=error):
        assert update_count._count_lines(["x"]) is None


def test_count_lines_can_count_only_the_lines_with_a_prefix() -> None:
    output = "NOTE: This is only a simulation!\nInst libc6 [2.36-9] (2.36-10)\nConf libc6 (2.36-10)\nInst zlib1g\n"
    with patch("update_count.subprocess_safe.run", return_value=_FakeProc(output)):
        assert update_count._count_lines(["x"], prefix="Inst ") == 2


def test_arch_sums_yay_and_checkupdates() -> None:
    with patch("update_count._count_lines", side_effect=[3, 5]):
        assert update_count._arch() == 8


def test_apt_check_is_read_up_to_the_first_field() -> None:
    with patch("update_count.subprocess_safe.run", return_value=_FakeProc("7;3")):
        assert update_count._apt_check() == 7


@pytest.mark.parametrize("answer", [_FakeProc("garbage"), subprocess.SubprocessError, FileNotFoundError("apt-check")])
def test_apt_check_that_is_missing_or_unreadable_gives_no_count(answer: object) -> None:
    kwargs = {"return_value": answer} if isinstance(answer, _FakeProc) else {"side_effect": answer}
    with patch("update_count.subprocess_safe.run", **kwargs):
        assert update_count._apt_check() is None


# Debian has no apt-check: it is Ubuntu's. The count there read 0 whatever was outstanding.
def test_debian_simulates_an_upgrade_where_apt_check_is_missing() -> None:
    def run(argv: list[str], timeout: float) -> _FakeProc:
        if argv[0] == update_count.APT_CHECK:
            raise FileNotFoundError(argv[0])
        assert argv == ["apt-get", "--simulate", "dist-upgrade"]
        return _FakeProc("Reading package lists...\nInst libc6 [2.36-9] (2.36-10)\nInst zlib1g [1] (2)\nConf libc6\n")

    with patch("update_count.subprocess_safe.run", side_effect=run):
        assert update_count._debian() == 2


def test_debian_prefers_apt_check_where_it_is_installed() -> None:
    with patch("update_count._apt_check", return_value=17), patch("update_count._count_lines") as count_lines:
        assert update_count._debian() == 17
    count_lines.assert_not_called()


# dnf 4 lists every newer version of a package unless it is told to stop at the latest:
# 33 lines for 27 updates on a Rocky Linux 9 image.
def test_fedora_counts_one_line_per_package() -> None:
    with patch("update_count.subprocess_safe.run", return_value=_FakeProc("curl-0:8.21.0-13.fc45.x86_64\n")) as run:
        assert update_count._fedora() == 1
    assert "--latest-limit=1" in run.call_args.args[0]


def release(identifier: str, like: str = "") -> dict[str, str]:
    return {"NAME": identifier.title(), "ID": identifier, **({"ID_LIKE": like} if like else {})}


# Every distribution but Ubuntu was counted as Arch. On Fedora and Debian neither Arch
# command exists, so `updates` read 0 there instead of the real count.
@pytest.mark.parametrize(
    ("os_release", "counter"),
    [
        (release("arch"), "arch"),
        (release("manjaro", "arch"), "arch"),
        (release("debian"), "debian"),
        (release("ubuntu", "debian"), "ubuntu"),
        (release("linuxmint", "ubuntu debian"), "ubuntu"),
        (release("fedora"), "fedora"),
        (release("rocky", "rhel centos fedora"), "rhel"),
    ],
)
def test_a_distribution_is_counted_with_its_own_package_manager(os_release: dict[str, str], counter: str) -> None:
    with (
        patch("update_count.platform.freedesktop_os_release", return_value=os_release),
        patch.dict(update_count.FAMILIES, {counter: lambda: 42}),
    ):
        assert update_count.count_outstanding_updates() == 42


def test_debian_and_ubuntu_are_counted_the_same_way() -> None:
    assert update_count.FAMILIES["ubuntu"] is update_count.FAMILIES["debian"]
    assert update_count.FAMILIES["rhel"] is update_count.FAMILIES["fedora"]


# A distribution with no counter here used to be counted as Arch, and so as 0.
def test_an_unknown_distribution_has_no_count() -> None:
    with (
        patch("update_count.platform.freedesktop_os_release", return_value=release("alpine")),
        pytest.raises(update_count.UncountableError, match="alpine"),
    ):
        update_count.count_outstanding_updates()


# Arch without yay and without pacman-contrib: nothing was asked, and 0 said "up to date".
def test_no_command_that_could_run_is_no_count() -> None:
    with (
        patch("update_count.subprocess_safe.run", side_effect=FileNotFoundError("missing")),
        pytest.raises(update_count.UncountableError),
    ):
        update_count._arch()


# apt-check reports on stderr; reading only stdout made every Ubuntu count 0.
def test_apt_check_is_read_from_stderr() -> None:
    proc = _FakeProc("")
    proc.stderr = "12;4"
    with patch("update_count.subprocess_safe.run", return_value=proc):
        assert update_count._apt_check() == 12


# Popen raises FileNotFoundError for a missing command. Uncaught, a machine without yay
# published 0 even when checkupdates had found updates.
def test_a_missing_command_counts_as_zero_without_hiding_the_others() -> None:
    def run(argv: list[str], timeout: float) -> _FakeProc:
        if argv[0] == "yay":
            raise FileNotFoundError(argv[0])
        return _FakeProc("linux\nmesa\n")

    with patch("update_count.subprocess_safe.run", side_effect=run):
        assert update_count._arch() == 2
