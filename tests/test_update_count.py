import subprocess
from unittest.mock import patch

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


def test_count_lines_returns_zero_on_subprocess_error() -> None:
    with patch(
        "update_count.subprocess_safe.run",
        side_effect=subprocess.SubprocessError,
    ):
        assert update_count._count_lines(["x"]) == 0


def test_count_lines_returns_zero_on_timeout() -> None:
    with patch(
        "update_count.subprocess_safe.run",
        side_effect=subprocess.TimeoutExpired(cmd="x", timeout=1),
    ):
        assert update_count._count_lines(["x"]) == 0


def test_arch_sums_yay_and_checkupdates() -> None:
    with patch("update_count._count_lines", side_effect=[3, 5]):
        assert update_count._arch() == 8


def test_ubuntu_parses_first_field() -> None:
    with patch("update_count.subprocess_safe.run", return_value=_FakeProc("7;3")):
        assert update_count._ubuntu() == 7


def test_ubuntu_returns_zero_on_malformed_output() -> None:
    with patch("update_count.subprocess_safe.run", return_value=_FakeProc("garbage")):
        assert update_count._ubuntu() == 0


def test_ubuntu_returns_zero_on_subprocess_error() -> None:
    with patch(
        "update_count.subprocess_safe.run",
        side_effect=subprocess.SubprocessError,
    ):
        assert update_count._ubuntu() == 0


def test_dispatches_to_ubuntu_on_ubuntu() -> None:
    with patch(
        "update_count.platform.freedesktop_os_release",
        return_value={"NAME": "Ubuntu"},
    ), patch("update_count._ubuntu", return_value=17):
        assert update_count.count_outstanding_updates() == 17


def test_dispatches_to_arch_otherwise() -> None:
    with patch(
        "update_count.platform.freedesktop_os_release",
        return_value={"NAME": "Arch Linux"},
    ), patch("update_count._arch", return_value=42):
        assert update_count.count_outstanding_updates() == 42


# apt-check reports on stderr; reading only stdout made every Ubuntu count 0.
def test_ubuntu_reads_apt_check_from_stderr() -> None:
    proc = _FakeProc("")
    proc.stderr = "12;4"
    with patch("update_count.subprocess_safe.run", return_value=proc):
        assert update_count._ubuntu() == 12


# Popen raises FileNotFoundError for a missing command. Uncaught, a machine without yay
# published 0 even when checkupdates had found updates.
def test_a_missing_command_counts_as_zero_without_hiding_the_others() -> None:
    def run(argv: list[str], timeout: float) -> _FakeProc:
        if argv[0] == "yay":
            raise FileNotFoundError(argv[0])
        return _FakeProc("linux\nmesa\n")
    with patch("update_count.subprocess_safe.run", side_effect=run):
        assert update_count._arch() == 2
