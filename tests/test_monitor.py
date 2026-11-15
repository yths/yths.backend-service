import json
import pathlib

import monitor


def test_absent_credentials_disable_rather_than_stop_the_service(tmp_path: pathlib.Path) -> None:
    assert monitor.read_credentials(str(tmp_path / "missing.json")) == {}


# A half-edited credentials file used to crash the service at start, in a restart loop.
def test_malformed_credentials_are_reported_and_ignored(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "credentials.json"
    path.write_text("{ not json")
    assert monitor.read_credentials(str(path)) == {}


def test_credentials_are_read(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "credentials.json"
    path.write_text(json.dumps({"IPINFO_TOKEN": "token"}))
    assert monitor.read_credentials(str(path)) == {"IPINFO_TOKEN": "token"}
