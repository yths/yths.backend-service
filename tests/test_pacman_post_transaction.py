import pathlib
from collections import namedtuple
from collections.abc import Iterator
from unittest.mock import patch

import pytest

import pacman_post_transaction
import update_count

_PwEntry = namedtuple("_PwEntry", ["pw_name", "pw_uid", "pw_gid", "pw_shell"])


def _entry(name: str, uid: int, shell: str = "/bin/bash") -> _PwEntry:
    return _PwEntry(pw_name=name, pw_uid=uid, pw_gid=uid, pw_shell=shell)


#: The real reader, kept before the fixture below puts a fixed range in its place.
read_uid_range = pacman_post_transaction._uid_range


# The range is read from the machine's own /etc/login.defs, which a test must not depend on.
@pytest.fixture(autouse=True)
def default_uid_range() -> Iterator[None]:
    with patch("pacman_post_transaction._uid_range", return_value=pacman_post_transaction.DEFAULT_UID_RANGE):
        yield


def test_primary_user_returns_lowest_regular_uid() -> None:
    fake = [
        _entry("root", 0),
        _entry("bin", 1, "/usr/bin/nologin"),
        _entry("user", 1000),
        _entry("other", 1001),
        _entry("nobody", 65534, "/usr/bin/nologin"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        u = pacman_post_transaction._primary_user()
    assert u is not None
    assert u.pw_name == "user"


def test_primary_user_returns_none_when_no_regular_users() -> None:
    fake = [
        _entry("root", 0),
        _entry("bin", 1, "/usr/bin/nologin"),
        _entry("nobody", 65534, "/usr/bin/nologin"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        assert pacman_post_transaction._primary_user() is None


def test_primary_user_skips_nologin_shells() -> None:
    fake = [
        _entry("svc", 1000, "/usr/bin/nologin"),
        _entry("real", 1001, "/bin/bash"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        u = pacman_post_transaction._primary_user()
    assert u is not None
    assert u.pw_name == "real"


def test_primary_user_skips_false_shells() -> None:
    fake = [
        _entry("svc", 1000, "/bin/false"),
        _entry("real", 1001, "/bin/bash"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        u = pacman_post_transaction._primary_user()
    assert u is not None
    assert u.pw_name == "real"


def test_primary_user_skips_uids_above_range() -> None:
    fake = [
        _entry("nobody", 65534, "/bin/bash"),
        _entry("svc", 60000, "/bin/bash"),
        _entry("real", 1000, "/bin/bash"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        u = pacman_post_transaction._primary_user()
    assert u is not None
    assert u.pw_name == "real"


def test_primary_user_skips_system_uids_below_1000() -> None:
    fake = [
        _entry("daemon", 999, "/bin/bash"),
        _entry("real", 1000, "/bin/bash"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        u = pacman_post_transaction._primary_user()
    assert u is not None
    assert u.pw_name == "real"


# A cap copied into the hook trimmed `updates` back to it after every pacman transaction,
# whatever the service was configured to keep.
def test_the_hook_does_not_trim_the_stream() -> None:
    with (
        patch("pacman_post_transaction.os.geteuid", return_value=1000),
        patch("pacman_post_transaction.update_count.count_outstanding_updates", return_value=4),
        patch("pacman_post_transaction.redis.Redis") as client,
    ):
        pacman_post_transaction.main()
    client.return_value.xadd.assert_called_once_with("updates", {"measurement": '{"outstanding_updates": 4}'})


LOGIN_DEFS = """# Min/max values for automatic uid selection in useradd(8)
#
UID_MIN\t\t\t  500
UID_MAX\t\t\t60000   # the last regular user
# System accounts
SYS_UID_MIN\t\t  100
SYS_UID_MAX\t\t  499
#UID_MIN 9999
"""


def uid_range(tmp_path: pathlib.Path, text: str | None) -> tuple[int, int]:
    path = tmp_path / "login.defs"
    if text is not None:
        path.write_text(text)
    return read_uid_range(path)


def test_the_uid_range_is_the_one_login_defs_states(tmp_path: pathlib.Path) -> None:
    assert uid_range(tmp_path, LOGIN_DEFS) == (500, 60000)


@pytest.mark.parametrize("text", [None, "", "UID_MIN\tmany\nUID_MAX\n", "SYS_UID_MIN 100\n"])
def test_a_login_defs_that_does_not_say_leaves_the_usual_range(tmp_path: pathlib.Path, text: str | None) -> None:
    assert uid_range(tmp_path, text) == (1000, 60000)


# 1000..59999 was written into the hook. Where regular users start at 500 it found nobody
# and the hook gave up before counting.
def test_the_primary_user_is_found_where_users_start_below_1000() -> None:
    fake = [_entry("daemon", 2, "/usr/bin/nologin"), _entry("first", 500), _entry("second", 501)]
    with (
        patch("pacman_post_transaction._uid_range", return_value=(500, 60000)),
        patch("pacman_post_transaction.pwd.getpwall", return_value=fake),
    ):
        user = pacman_post_transaction._primary_user()
        assert user is not None
        assert user.pw_name == "first"


def test_an_account_past_the_range_is_nobody_to_run_as() -> None:
    fake = [_entry("root", 0), _entry("nobody", 65534, "/bin/bash")]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        assert pacman_post_transaction._primary_user() is None


# UID_MAX is the last UID useradd hands out, so an account with exactly that UID is a user.
def test_the_last_uid_of_the_range_is_a_regular_user() -> None:
    with patch("pacman_post_transaction.pwd.getpwall", return_value=[_entry("last", 60000)]):
        user = pacman_post_transaction._primary_user()
        assert user is not None
        assert user.pw_name == "last"


# A count that could not be taken was published as 0, which reads as "up to date".
def test_a_count_that_cannot_be_taken_is_published_as_unknown() -> None:
    with (
        patch("pacman_post_transaction.os.geteuid", return_value=1000),
        patch(
            "pacman_post_transaction.update_count.count_outstanding_updates",
            side_effect=update_count.UncountableError("no package manager known for alpine"),
        ),
        patch("pacman_post_transaction.redis.Redis") as client,
    ):
        pacman_post_transaction.main()
    client.return_value.xadd.assert_called_once_with("updates", {"measurement": '{"outstanding_updates": null}'})
