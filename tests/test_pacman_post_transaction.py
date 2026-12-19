from collections import namedtuple
from unittest.mock import patch

import pacman_post_transaction

_PwEntry = namedtuple("PwEntry", ["pw_name", "pw_uid", "pw_gid", "pw_shell"])


def _entry(name: str, uid: int, shell: str = "/bin/bash") -> tuple:
    return _PwEntry(pw_name=name, pw_uid=uid, pw_gid=uid, pw_shell=shell)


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
    assert u.pw_name == "real"


def test_primary_user_skips_false_shells() -> None:
    fake = [
        _entry("svc", 1000, "/bin/false"),
        _entry("real", 1001, "/bin/bash"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        u = pacman_post_transaction._primary_user()
    assert u.pw_name == "real"


def test_primary_user_skips_uids_above_range() -> None:
    fake = [
        _entry("nobody", 65534, "/bin/bash"),
        _entry("svc", 60000, "/bin/bash"),
        _entry("real", 1000, "/bin/bash"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        u = pacman_post_transaction._primary_user()
    assert u.pw_name == "real"


def test_primary_user_skips_system_uids_below_1000() -> None:
    fake = [
        _entry("daemon", 999, "/bin/bash"),
        _entry("real", 1000, "/bin/bash"),
    ]
    with patch("pacman_post_transaction.pwd.getpwall", return_value=fake):
        u = pacman_post_transaction._primary_user()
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
