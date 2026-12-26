import pathlib
import socket
import threading
import urllib.parse
import urllib.request
from typing import Any
from unittest.mock import Mock

import pytest

import withings_login
from jobs import withings

CALLBACK = "http://localhost:8642/"


def test_the_page_to_agree_on_asks_for_measurements_and_nothing_more() -> None:
    url = urllib.parse.urlsplit(withings_login.authorize_url("app", CALLBACK, "this-run"))
    assert f"{url.scheme}://{url.netloc}{url.path}" == withings.AUTHORIZE_URL
    assert urllib.parse.parse_qs(url.query) == {
        "response_type": ["code"],
        "client_id": ["app"],
        "scope": ["user.metrics"],
        "redirect_uri": [CALLBACK],
        "state": ["this-run"],
    }


def test_the_code_is_read_from_the_address_the_browser_was_sent_to() -> None:
    assert withings_login.code_from("/?code=the-code&state=this-run", "this-run") == "the-code"
    pasted = "  https://example.org/callback?state=this-run&code=the-code\n"
    assert withings_login.code_from(pasted, "this-run") == "the-code"


# The listener takes whatever asks it. Any page open in the browser can send a code of its
# own to localhost, and the tokens stored would then be for an account of its choosing.
@pytest.mark.parametrize("address", ["/?code=the-code&state=another-run", "/?code=the-code", "/"])
def test_a_code_that_does_not_answer_this_run_is_refused(address: str) -> None:
    with pytest.raises(ValueError, match="does not answer"):
        withings_login.code_from(address, "this-run")


def test_declining_is_said_as_withings_says_it() -> None:
    with pytest.raises(ValueError, match="access_denied"):
        withings_login.code_from("/?error=access_denied&state=this-run", "this-run")


@pytest.mark.parametrize(
    ("redirect_uri", "local"),
    [
        (CALLBACK, True),
        ("http://127.0.0.1:9000/callback", True),
        # No port is port 80, which a user's script cannot listen on.
        ("http://localhost/", False),
        ("https://localhost:8642/", False),
        ("https://example.org/callback", False),
    ],
)
def test_only_an_address_on_this_machine_is_listened_on(redirect_uri: str, local: bool) -> None:
    assert withings_login.is_local(redirect_uri) is local


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def ask_when_listening(port: int, *paths: str) -> threading.Thread:
    """A browser: asks for each path once the listener is there."""

    def ask() -> None:
        for path in paths:
            for _attempt in range(200):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2).read()
                    break
                except OSError:
                    threading.Event().wait(0.01)

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    return thread


# A browser asks for the icon of a page as well, and may do so first.
def test_the_listener_waits_for_the_request_that_carries_the_answer(capfd: pytest.CaptureFixture[str]) -> None:
    port = free_port()
    browser = ask_when_listening(port, "/favicon.ico", "/?code=the-code&state=this-run")

    assert withings_login.listen(f"http://127.0.0.1:{port}/") == "/?code=the-code&state=this-run"

    browser.join(timeout=5)
    # http.server prints every request line unless told not to, and this one is a credential.
    assert "the-code" not in "".join(capfd.readouterr())


def test_the_listener_gives_up_on_a_browser_that_does_not_come(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(withings_login, "WAIT", 0.05)
    assert withings_login.listen(f"http://127.0.0.1:{free_port()}/") is None


def test_the_code_is_exchanged_with_the_address_it_was_sent_to() -> None:
    response = Mock(status_code=200)
    response.json.return_value = {"status": 0, "body": {"access_token": "access-1", "refresh_token": "refresh-1"}}
    post = Mock(return_value=response)

    body = withings_login.exchange("the-code", "app", "app-secret", CALLBACK, post=post)

    assert body == {"access_token": "access-1", "refresh_token": "refresh-1"}
    assert post.call_args.args == (withings.OAUTH_URL,)
    assert post.call_args.kwargs["data"] == {
        "action": "requesttoken",
        "grant_type": "authorization_code",
        "client_id": "app",
        "client_secret": "app-secret",
        "code": "the-code",
        "redirect_uri": CALLBACK,
    }


def test_the_application_is_read_from_the_credentials(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "credentials.json"
    path.write_text('{"WITHINGS_CLIENT_ID": "app", "WITHINGS_CLIENT_SECRET": "app-secret"}', encoding="utf-8")
    assert withings_login.read_credentials(str(path)) == ("app", "app-secret")


@pytest.mark.parametrize("content", [None, "{not json", "[]", "{}", '{"WITHINGS_CLIENT_ID": null}'])
def test_credentials_that_are_not_there_are_empty(tmp_path: pathlib.Path, content: str | None) -> None:
    path = tmp_path / "credentials.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert withings_login.read_credentials(str(path))[0] == ""


@pytest.fixture
def signing_in(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> dict[str, Any]:
    """``main`` with a browser that agrees at once and a Withings that hands out tokens."""
    seen: dict[str, Any] = {"opened": [], "answer": "/?code=the-code&state={state}"}

    def listen(_redirect_uri: str) -> str:
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(seen["opened"][0]).query)["state"][0]
        return str(seen["answer"]).format(state=state)

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["withings_login.py"])
    monkeypatch.setattr(withings_login, "read_credentials", lambda: ("app", "app-secret"))
    monkeypatch.setattr(withings_login.webbrowser, "open", seen["opened"].append)
    monkeypatch.setattr(withings_login, "listen", listen)
    monkeypatch.setattr(
        withings_login,
        "exchange",
        lambda *_arguments: {"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 10800},
    )
    return seen


def test_signing_in_leaves_the_tokens_where_the_service_reads_them(
    signing_in: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert withings_login.main() == 0

    stored = withings.Tokens().read()
    assert stored is not None
    assert (stored["access_token"], stored["refresh_token"]) == ("access-1", "refresh-1")
    # A terminal is scrolled back through, shared and pasted from.
    printed = "".join(capsys.readouterr())
    assert "access-1" not in printed
    assert "refresh-1" not in printed
    assert "app-secret" not in printed


def test_an_answer_to_another_sign_in_stores_nothing(
    signing_in: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    signing_in["answer"] = "/?code=the-code&state=somebody-else-s"

    assert withings_login.main() == 1

    assert withings.Tokens().read() is None
    assert "not signed in" in capsys.readouterr().err


def test_without_an_application_no_page_is_opened(
    signing_in: dict[str, Any], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(withings_login, "read_credentials", lambda: ("", ""))

    assert withings_login.main() == 1

    assert signing_in["opened"] == []
    assert "WITHINGS_CLIENT_ID" in capsys.readouterr().err
