"""Fetch service: reads web pages for the agent in the dev container.

The dev container may reach only allowlisted hosts. This service may read any
public HTTPS page and returns its text, so that the agent can bring its
knowledge up to date without the dev container itself reaching arbitrary
hosts. It sees the whole URL, which the egress proxy cannot, and refuses URLs
that are likely to carry secrets or to reach inside.

    GET /fetch?url=<https URL>   text of the page, or a refusal with a reason
    GET /health                  200 when the service runs

Its own requests go through the egress proxy (FETCH_PROXY), which denies
private, loopback and link-local destinations after DNS resolution and logs
every connection. Standard library only, for Python 3.11 and later.
"""

import email.message
import html.parser
import http.client
import http.server
import ipaddress
import os
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import IO

PROXY = os.environ.get("FETCH_PROXY", "http://proxy-fetch:3129")
LISTEN_PORT = int(os.environ.get("FETCH_PORT", "8080"))

MAX_URL_LENGTH = 2048
MAX_REDIRECTS = 5
MAX_BODY_BYTES = 5 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
TIMEOUT_SECONDS = 20
DEADLINE_SECONDS = 45
MAX_CONCURRENT = 8
USER_AGENT = "Mozilla/5.0 (compatible; devenv-fetch/1)"

# Token formats that must never leave in a URL. Matched against the URL as
# given and in its percent-decoded forms.
TOKEN_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    # App tokens: ghs_<app id>_<JWT>. A JWT starts with "eyJ". GitHub's own
    # pattern, ghs_[A-Za-z0-9._-]{36,}, also matches ordinary page names.
    re.compile(r"gh[pousr]_[A-Za-z0-9._-]*eyJ[A-Za-z0-9_-]{10,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
]

# The last label of a host name must be a top-level domain, not a number:
# resolvers accept numeric hosts such as 2130706433 or 0x7f.1 for 127.0.0.1.
TLD = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$")
# urllib decodes percent signs in the host before it connects. Only these
# characters are accepted, so the host checked is the host connected to.
HOST_CHARACTERS = re.compile(r"^[a-z0-9._-]+$")

TEXT_TYPES = {
    "application/json",
    "application/xml",
    "application/xhtml+xml",
    "application/rss+xml",
    "application/atom+xml",
}


class Refused(Exception):
    """The request is refused by policy. The message says why."""


def decoded_forms(url: str) -> set[str]:
    forms = {url}
    once = urllib.parse.unquote_plus(url)
    forms.add(once)
    forms.add(urllib.parse.unquote_plus(once))
    return forms


def check_url(url: str) -> str:
    """Returns the URL to fetch, without its fragment, or raises Refused."""
    if len(url) > MAX_URL_LENGTH:
        raise Refused(f"the URL is longer than {MAX_URL_LENGTH} characters")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise Refused("the URL contains whitespace or control characters")
    for form in decoded_forms(url):
        if any(pattern.search(form) for pattern in TOKEN_PATTERNS):
            raise Refused("the URL contains something that looks like a token")
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise Refused(f"the URL cannot be parsed: {error}") from None
    if parts.scheme.lower() != "https":
        raise Refused("only https:// URLs are fetched")
    if "@" in parts.netloc:
        raise Refused("the URL contains user information")
    if port not in (None, 443):
        raise Refused("only port 443 is fetched")
    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise Refused("the URL has no host")
    if not host.isascii():
        raise Refused("the host name is not ASCII; use its xn-- form")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise Refused("the host is an IP address; use a host name")
    if not HOST_CHARACTERS.match(host):
        raise Refused("the host name contains characters other than a-z, 0-9, '.', '-' and '_'")
    labels = host.split(".")
    if len(labels) < 2 or not TLD.match(labels[-1]):
        raise Refused("the host is not a public host name")
    # Non-ASCII characters in the path or query are sent percent-encoded.
    safe = "/:@!$&'()*+,;=%-._~?"
    return urllib.parse.urlunsplit(
        parts._replace(
            path=urllib.parse.quote(parts.path, safe=safe),
            query=urllib.parse.quote(parts.query, safe=safe),
            fragment="",
        )
    )


def redact(url: str) -> str:
    """The URL for logs: withheld when any decoded form looks like it holds a
    token, otherwise with user information removed."""
    for form in decoded_forms(url):
        if any(pattern.search(form) for pattern in TOKEN_PATTERNS):
            return "[URL withheld: it contains something that looks like a token]"
    return re.sub(r"(?<=://)[^/?#]*@", "[redacted]@", url)


def one_line(text: str) -> str:
    """Text with whitespace and unprintable characters percent-encoded, so a
    value cannot start a new line in the log."""
    return "".join(
        c if c.isprintable() and not c.isspace() else urllib.parse.quote(c, safe="") for c in text
    )


class CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Follows at most MAX_REDIRECTS redirects, each through check_url."""

    max_redirections = MAX_REDIRECTS

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: email.message.Message,
        newurl: str,
    ) -> urllib.request.Request:
        newurl = urllib.parse.urljoin(req.full_url, newurl)
        try:
            checked = check_url(newurl)
        except Refused:
            fp.close()  # The base class closes it only when the redirect is followed.
            raise
        return urllib.request.Request(checked, headers=request_headers(), method="GET")


def request_headers() -> dict[str, str]:
    """The only headers sent. Nothing the caller sends is passed on."""
    return {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
        "Accept-Encoding": "identity",
    }


def build_opener(
    proxy: str = PROXY, context: ssl.SSLContext | None = None
) -> urllib.request.OpenerDirector:
    """An opener for HTTPS through the proxy only: no HTTP, file, FTP or data
    handlers, no cookies, no proxy settings from the environment. `context`
    replaces the system's TLS trust store; the tests use it."""
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.ProxyHandler({"https": proxy}),
        urllib.request.HTTPSHandler(context=context),
        CheckedRedirects(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
    ):
        opener.add_handler(handler)
    return opener


def media_type(content_type: str | None) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def is_text(content_type: str | None) -> bool:
    kind = media_type(content_type)
    return kind.startswith("text/") or kind in TEXT_TYPES or kind.endswith(("+json", "+xml"))


def charset(content_type: str | None) -> str:
    match = re.search(r"charset=\"?([A-Za-z0-9_.:-]+)", content_type or "")
    return match.group(1) if match else "utf-8"


def read_limited(response: http.client.HTTPResponse, deadline: float) -> bytes:
    # read1 returns what has arrived instead of waiting for a full chunk, so
    # the deadline is checked after every piece; one wait is at most
    # TIMEOUT_SECONDS.
    chunks: list[bytes] = []
    size = 0
    while True:
        if time.monotonic() > deadline:
            raise Refused(f"the page took longer than {DEADLINE_SECONDS} seconds")
        chunk = response.read1(65536)
        if not chunk:
            return b"".join(chunks)
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise Refused(f"the page is larger than {MAX_BODY_BYTES} bytes")
        chunks.append(chunk)


class TextExtractor(html.parser.HTMLParser):
    """HTML to plain text with headings, list items, links and preformatted
    blocks kept readable. Scripts, styles and other non-content are dropped."""

    SKIP = {"script", "style", "noscript", "template", "svg", "iframe", "object", "canvas", "head"}
    BLOCK = {
        "p",
        "div",
        "section",
        "article",
        "main",
        "header",
        "footer",
        "nav",
        "aside",
        "table",
        "tr",
        "ul",
        "ol",
        "dl",
        "dt",
        "dd",
        "blockquote",
        "figure",
        "figcaption",
        "form",
        "br",
        "hr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "li",
        "pre",
        "details",
        "summary",
    }

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.parts: list[str] = []
        self.skip_depth = 0
        self.pre_depth = 0
        self.title: list[str] = []
        self.in_title = False
        self.link: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self.in_title = True
        if tag == "body":
            # HTML may leave out </head>; the body ends it.
            self.skip_depth = 0
        if tag in self.SKIP:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("#" * int(tag[1]) + " ")
        elif tag == "li":
            self.parts.append("- ")
        elif tag in ("td", "th"):
            self.parts.append(" | ")
        elif tag == "pre":
            self.pre_depth += 1
            self.parts.append("```\n")
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            if href and not href.startswith(("#", "javascript:", "mailto:")):
                self.link = urllib.parse.urljoin(self.base_url, href)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag in self.SKIP:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if self.skip_depth:
            return
        if tag == "a" and self.link:
            self.parts.append(f" <{self.link}>")
            self.link = None
        elif tag == "pre":
            self.pre_depth = max(0, self.pre_depth - 1)
            self.parts.append("\n```")
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title.append(data)
        if self.skip_depth:
            return
        if self.pre_depth:
            self.parts.append(data)
        else:
            self.parts.append(re.sub(r"\s+", " ", data))

    def text(self) -> str:
        raw = "".join(self.parts)
        lines = [line.rstrip() for line in raw.split("\n")]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        title = " ".join("".join(self.title).split())
        return f"# {title}\n\n{text}" if title and not text.startswith("# ") else text


def to_text(content_type: str | None, body: bytes, url: str) -> str:
    text = body.decode(charset(content_type), errors="replace")
    if media_type(content_type) in ("text/html", "application/xhtml+xml"):
        extractor = TextExtractor(url)
        extractor.feed(text)
        extractor.close()
        text = extractor.text()
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + f"\n\n[truncated at {MAX_TEXT_CHARS} characters]"
    return text


def fetch(url: str, opener: urllib.request.OpenerDirector | None = None) -> tuple[str, str, str]:
    """Returns (final URL, content type, text). Raises Refused or OSError."""
    checked = check_url(url)
    opener = opener or build_opener()
    request = urllib.request.Request(checked, headers=request_headers(), method="GET")
    deadline = time.monotonic() + DEADLINE_SECONDS
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            final_url = response.geturl()
            content_type = response.headers.get("Content-Type", "")
            if not is_text(content_type):
                raise Refused(
                    f"the page is not text ({media_type(content_type) or 'no content type'})"
                )
            body = read_limited(response, deadline)
    except urllib.error.HTTPError as error:
        error.close()  # It holds the response and its connection.
        raise OSError(f"the server answered HTTP {error.code}") from None
    except urllib.error.URLError as error:
        if isinstance(error.reason, Refused):
            raise error.reason from None
        raise OSError(f"the page could not be fetched: {error.reason}") from None
    return final_url, content_type, to_text(content_type, body, final_url)


def log(verdict: str, status: int, size: int, url: str, detail: str = "") -> None:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    line = f"{stamp} {verdict} {status} {size} {one_line(redact(url))}"
    if detail:
        line += " " + " ".join(one_line(word) for word in detail.split())
    print(line, file=sys.stdout, flush=True)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "devenv-fetch"
    sys_version = ""
    slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the base class names it so
        pass  # One line per fetch is logged by log() instead.

    def reply(self, status: int, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - the base class names it so
        parts = urllib.parse.urlsplit(self.path)
        if parts.path == "/health":
            self.reply(200, "ok\n")
            return
        if parts.path != "/fetch":
            self.reply(404, "use GET /fetch?url=<https URL>\n")
            return
        urls = urllib.parse.parse_qs(parts.query).get("url", [])
        if len(urls) != 1:
            self.reply(400, "give exactly one url parameter\n")
            return
        url = urls[0]
        if not self.slots.acquire(blocking=False):
            log("busy", 503, 0, url)
            self.reply(503, f"busy: at most {MAX_CONCURRENT} fetches at a time\n")
            return
        try:
            final_url, content_type, text = fetch(url)
        except Refused as reason:
            log("refused", 403, 0, url, str(reason))
            self.reply(403, f"refused: {reason}\n")
        except OSError as error:  # TimeoutError is an OSError
            log("failed", 502, 0, url, str(error))
            self.reply(502, f"failed: {error}\n")
        except Exception as error:  # A bug must not leave the caller without an answer.
            log("error", 500, 0, url, type(error).__name__)
            self.reply(500, f"error: {type(error).__name__}\n")
        else:
            log("ok", 200, len(text), final_url)
            self.reply(
                200, f"URL: {final_url}\nContent-Type: {media_type(content_type)}\n\n{text}\n"
            )
        finally:
            self.slots.release()

    def do_POST(self) -> None:  # noqa: N802
        self.reply(405, "only GET\n")

    do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_POST


def main() -> None:
    server = http.server.ThreadingHTTPServer(("0.0.0.0", LISTEN_PORT), Handler)
    server.daemon_threads = True
    print(f"fetch service on port {LISTEN_PORT}, through {PROXY}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
