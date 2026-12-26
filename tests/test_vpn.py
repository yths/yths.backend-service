import subprocess
from unittest.mock import patch

from jobs import vpn

_STATUS = """Status: Connected
Server: is111.nordvpn.com
Country: Iceland
City: Reykjavik
IP: 45.133.193.1
"""


def test_parse_status_reads_country_and_city():
    assert vpn.parse_status(_STATUS) == {"country": "Iceland", "city": "Reykjavik"}


def test_parse_status_keeps_missing_fields_empty():
    # The keys are part of the published schema; dropping one makes the consumer raise
    # rather than render a blank, and a KeyError in a poll loop is permanent.
    assert vpn.parse_status("Status: Disconnected") == {"country": "", "city": ""}


def test_parse_status_survives_a_colon_in_the_value():
    assert vpn.parse_status("City: Frankfurt: Main")["city"] == "Frankfurt: Main"


def test_connected_is_read_from_the_kernel_not_the_cli():
    # /sys/class/net is the kernel's own view of the link, so a slow or erroring nordvpn
    # process cannot be reported as a disconnection.
    with patch("jobs.vpn.os.path.exists", side_effect=lambda path: path.endswith("nordlynx")):
        assert vpn.is_connected() is True


def test_disconnected_when_no_tunnel_interface_exists():
    with patch("jobs.vpn.os.path.exists", return_value=False):
        assert vpn.is_connected() is False


def test_collect_spends_no_subprocess_while_disconnected():
    # Most ticks are disconnected ticks; the location lookup is the only expensive part and
    # there is nothing to look up when the link is down.
    with patch("jobs.vpn.is_connected", return_value=False), \
         patch("shared.subprocess_safe.run") as run:
        assert vpn.collect({}) == {"connected": False, "country": "", "city": ""}
    run.assert_not_called()


def test_collect_publishes_the_link_state_when_the_cli_times_out():
    # The link is up whether or not nordvpn answers; reporting it as down because the CLI
    # hung would be a lie the kernel could have contradicted.
    with patch("jobs.vpn.is_connected", return_value=True), \
         patch("jobs.vpn.shutil.which", return_value="/usr/bin/nordvpn"), \
         patch("shared.subprocess_safe.run", side_effect=subprocess.SubprocessError):
        assert vpn.collect({}) == {"connected": True, "country": "", "city": ""}
