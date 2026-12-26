from jobs import vpn

NORDVPN_STATUS = """Status: Connected
Hostname: de1234.nordvpn.com
Country: Germany
City: Frankfurt
Current technology: NORDLYNX
"""


def test_country_and_city_are_read_from_nordvpn_status() -> None:
    assert vpn.parse_status(NORDVPN_STATUS) == ("Germany", "Frankfurt")


def test_a_disconnected_status_yields_empty_strings() -> None:
    assert vpn.parse_status("Status: Disconnected\n") == ("", "")
