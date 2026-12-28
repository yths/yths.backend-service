#!/usr/bin/env python3
"""Sign the service in to a Withings account, once, in a browser.

Withings hands out tokens through the OAuth 2 authorization-code flow: a person agrees on a
page of theirs, the browser is sent back to the application's callback address with a code,
and the code is exchanged for the tokens within 30 seconds. This script is the application
for that one moment. It opens the page, takes the code -- by listening on the callback
address if that is on this machine, by asking for the address the browser ended up at if it
is not -- and stores the tokens where ``jobs/withings.py`` reads and renews them.

It needs ``WITHINGS_CLIENT_ID`` and ``WITHINGS_CLIENT_SECRET`` in ~/.config/credentials.json,
from an application registered at https://developer.withings.com/dashboard/ whose callback
address is the one given here:

    python3 withings_login.py
    python3 withings_login.py --redirect-uri https://example.org/callback
"""

import argparse
import http.server
import json
import pathlib
import secrets
import sys
import urllib.parse
import webbrowser
from typing import Any

import requests

from jobs import withings

CREDENTIALS_PATH = pathlib.Path("~/.config/credentials.json").expanduser()
#: An address on this machine, so the code never leaves it. It has to be the application's
#: callback address at Withings, to the letter.
REDIRECT_URI = "http://localhost:8642/"
#: How long the browser is waited for. The 30 seconds of the code only start once it is sent.
WAIT = 300


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    """The page on which the account's owner agrees."""
    query = {
        "response_type": "code",
        "client_id": client_id,
        "scope": withings.SCOPE,
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{withings.AUTHORIZE_URL}?{urllib.parse.urlencode(query)}"


def code_from(address: str, state: str) -> str:
    """The authorization code in ``address``, the callback address as the browser was sent to it.

    Raises ``ValueError`` saying why there is none: the owner declined, or the answer is not
    the one to this script's question.
    """
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(address.strip()).query)
    if query.get("state", [""])[0] != state:
        # The state is this run's secret: an address without it was not sent by the page
        # this script opened.
        raise ValueError("the address does not answer this sign-in")
    code = query.get("code", [""])[0]
    if not code:
        raise ValueError(query.get("error", ["no code in the address"])[0])
    return code


def is_local(redirect_uri: str) -> bool:
    """Whether the callback address is one this script can listen on."""
    parts = urllib.parse.urlsplit(redirect_uri)
    return parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1") and parts.port is not None


def listen(redirect_uri: str) -> str | None:
    """Wait for the browser on the callback address; the address it asked for, or ``None``."""
    parts = urllib.parse.urlsplit(redirect_uri)
    asked: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            # A browser also asks for /favicon.ico; only the callback carries a query.
            if "?" in self.path:
                asked.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Withings has answered. This tab can be closed; the terminal has the rest.\n")

        def log_message(self, *_arguments: Any) -> None:
            # The request line holds the code, and the default is to print it.
            return

    class Server(http.server.HTTPServer):
        timeout = WAIT
        gave_up = False

        def handle_timeout(self) -> None:
            self.gave_up = True

    with Server((parts.hostname or "localhost", parts.port or 0), Handler) as server:
        while not asked and not server.gave_up:
            server.handle_request()
    return asked[0] if asked else None


def exchange(
    code: str, client_id: str, client_secret: str, redirect_uri: str, post: Any = requests.post
) -> dict[str, Any]:
    """The tokens for ``code``. Raises ``withings.UnavailableError``."""
    return withings.call(
        post,
        withings.OAUTH_URL,
        {
            "action": "requesttoken",
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
        },
    )


def read_credentials(path: pathlib.Path = CREDENTIALS_PATH) -> tuple[str, str]:
    """The application's id and secret, each empty where the file does not hold it."""
    try:
        with path.open(encoding="utf-8") as handle:
            credentials = json.load(handle)
    except (OSError, ValueError):
        return "", ""
    if not isinstance(credentials, dict):
        return "", ""
    return str(credentials.get("WITHINGS_CLIENT_ID") or ""), str(credentials.get("WITHINGS_CLIENT_SECRET") or "")


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument(
        "--redirect-uri", default=REDIRECT_URI, help=f"the application's callback address (default: {REDIRECT_URI})"
    )
    parser.add_argument("--no-browser", action="store_true", help="print the address to open, and open nothing")
    arguments = parser.parse_args()

    client_id, client_secret = read_credentials()
    if not client_id or not client_secret:
        print(f"WITHINGS_CLIENT_ID and WITHINGS_CLIENT_SECRET are not in {CREDENTIALS_PATH}", file=sys.stderr)
        return 1

    state = secrets.token_urlsafe(24)
    url = authorize_url(client_id, arguments.redirect_uri, state)
    print(f"Agree on this page, signed in to the Withings account to read:\n\n    {url}\n")
    if not arguments.no_browser:
        webbrowser.open(url)

    if is_local(arguments.redirect_uri):
        print(f"waiting for the browser on {arguments.redirect_uri} ...")
        address = listen(arguments.redirect_uri)
        if address is None:
            print("the browser did not come back", file=sys.stderr)
            return 1
    else:
        print("The browser ends up at the callback address, with a code in it that is good for 30 seconds.")
        address = input("Paste that address here, at once: ")

    try:
        code = code_from(address, state)
        tokens = withings.Tokens()
        with tokens.locked():
            tokens.store(exchange(code, client_id, client_secret, arguments.redirect_uri))
    except (ValueError, withings.UnavailableError) as error:
        print(f"not signed in: {error}", file=sys.stderr)
        return 1
    print(f"signed in; the tokens are in {tokens.path}, and the service reads them at its next sample")
    return 0


if __name__ == "__main__":
    sys.exit(main())
