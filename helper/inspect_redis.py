#!/usr/bin/env python3
"""Watch every key in the configured Redis database, live, in a terminal.

The published streams are the contract between this service and whatever renders them, so
the fastest way to answer "is the bar wrong, or is the backend?" is to look at what is
actually in the database. Every key is listed with its length, the age of its newest entry
and a preview of that entry's payload -- decoded the way a consumer decodes it, so a
malformed measurement looks malformed here too.

Connection settings come from the same ``BACKEND_REDIS_*`` variables the service uses.
"""

import argparse
import json
import os
import select
import sys
import termios
import time
import tty
from typing import Any

import redis
import redis.exceptions
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

import shared.publish

KEYBINDINGS = [
    ("q", "quit (Ctrl+C also works)"),
    ("?  /  h", "toggle this help"),
]

#: Wide enough for a measurement's worth of key=value pairs on a normal terminal.
PREVIEW_WIDTH = 80


def _decode(value: Any) -> str:
    """Bytes as UTF-8, anything else as its ``str``; never raises on binary."""
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return repr(value)
    return str(value)


def _truncate(text: str, limit: int = PREVIEW_WIDTH) -> str:
    text = text.replace("\n", " ")
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def _format_measurement(payload: Any) -> str:
    """Render a stream entry the way a consumer reads it: one JSON ``measurement`` field."""
    raw = payload.get(b"measurement") if isinstance(payload, dict) else None
    if raw is not None:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _truncate(_decode(raw))
        if isinstance(data, dict):
            if not data:
                return "{}"
            return "  ".join(f"{key}={_truncate(str(value), 40)}" for key, value in data.items())
        return _truncate(json.dumps(data))
    rendered = ", ".join(f"{_decode(k)}={_decode(v)}" for k, v in payload.items())
    return _truncate(rendered) if rendered else "[no fields]"


def _stream_age(entry_id: Any) -> str:
    """Age of a stream entry id (``<ms>-<seq>``) as a short human string."""
    try:
        milliseconds = int(entry_id.split("-", 1)[0])
    except (ValueError, AttributeError):
        return "?"
    seconds = max(0.0, time.time() - milliseconds / 1000.0)
    if seconds < 1:
        return f"{seconds * 1000:.0f}ms"
    if seconds < 60:
        return f"{seconds:.1f}s"
    if seconds < 3600:
        return f"{seconds / 60:.1f}m"
    if seconds < 86400:
        return f"{seconds / 3600:.1f}h"
    return f"{seconds / 86400:.1f}d"


def peek(r: redis.Redis, key: bytes, key_type: str) -> tuple[str, str, str]:
    """``(size, age, preview)`` for one key, read according to its type.

    Only streams carry an age: for every other type Redis records no write time, and an
    em dash is more honest than a number that would have to be invented.
    """
    if key_type == "stream":
        try:
            length = r.xlen(key)
            entries = r.xrevrange(key, count=1)
        except redis.exceptions.RedisError as error:
            return ("?", "—", f"[stream error: {error}]")
        if not entries:
            return (str(length), "—", "[empty]")
        entry_id, payload = entries[0]
        decoded_id = _decode(entry_id)
        preview = f"{decoded_id}  {_format_measurement(payload)}"
        return (str(length), _stream_age(decoded_id), preview)

    if key_type == "string":
        value = r.get(key)
        if value is None:
            return ("0", "—", "[nil]")
        return (str(len(value)), "—", _truncate(_decode(value)))

    if key_type == "list":
        head = r.lrange(key, 0, 0)
        return (str(r.llen(key)), "—", _truncate(_decode(head[0])) if head else "[empty]")

    if key_type == "hash":
        length = r.hlen(key)
        _cursor, fields = r.hscan(key, count=3)
        items = list(fields.items())[:3]
        preview = ", ".join(f"{_decode(k)}={_truncate(_decode(v), 30)}" for k, v in items)
        if length > len(items):
            preview += f", … (+{length - len(items)})"
        return (str(length), "—", preview or "[empty]")

    if key_type == "set":
        members = list(r.sscan_iter(key, count=3))[:3]
        return (str(r.scard(key)), "—", ", ".join(_decode(m) for m in members) or "[empty]")

    if key_type == "zset":
        members = r.zrange(key, 0, 2, withscores=True)
        preview = ", ".join(f"{_decode(m)}={score}" for m, score in members)
        return (str(r.zcard(key)), "—", preview or "[empty]")

    return ("?", "—", f"[unknown type: {key_type}]")


def scan_keys(r: redis.Redis) -> list[bytes]:
    return sorted(r.scan_iter(match="*", count=200))


def _help_panel() -> Panel:
    text = Text()
    for index, (key, description) in enumerate(KEYBINDINGS):
        if index:
            text.append("\n")
        text.append(key, style="bold cyan")
        text.append(f"  {description}", style="dim")
    return Panel(text, title="keys", border_style="dim", expand=False)


def render(
    r: redis.Redis, last_update: float, error: str | None, show_help: bool = False
) -> RenderableType:
    """The whole frame: one row per key, plus the help panel when it is toggled on."""
    title = f"Redis @ {shared.publish.HOST}:{shared.publish.PORT} db={shared.publish.DB}"
    if error:
        caption = f"[red]error:[/red] {error}   ·   press ? for help"
    else:
        caption = f"updated {time.monotonic() - last_update:.1f}s ago   ·   press ? for help"

    table = Table(title=title, caption=caption, expand=True)
    table.add_column("key", style="cyan", no_wrap=True)
    table.add_column("type", style="magenta", no_wrap=True)
    table.add_column("size", justify="right", style="green", no_wrap=True)
    table.add_column("age", justify="right", style="yellow", no_wrap=True)
    table.add_column("latest", overflow="fold")

    def framed(renderable: RenderableType) -> RenderableType:
        return Group(renderable, _help_panel()) if show_help else renderable

    if error:
        return framed(table)

    try:
        keys = scan_keys(r)
    except redis.exceptions.RedisError as scan_error:
        table.caption = f"[red]scan error:[/red] {scan_error}   ·   press ? for help"
        return framed(table)

    if not keys:
        table.add_row("—", "—", "—", "—", Text("(db is empty)", style="dim"))
        return framed(table)

    for key in keys:
        try:
            key_type = _decode(r.type(key))
        except redis.exceptions.RedisError as type_error:
            table.add_row(_decode(key), "?", "?", "—", f"[type error: {type_error}]")
            continue
        try:
            size, age, latest = peek(r, key, key_type)
        except redis.exceptions.RedisError as peek_error:
            size, age, latest = "?", "—", f"[peek error: {peek_error}]"
        table.add_row(_decode(key), key_type, size, age, latest)

    return framed(table)


def _setup_stdin() -> list[Any] | None:
    """Put the terminal in cbreak mode so a keypress arrives without a newline."""
    if not sys.stdin.isatty():
        return None
    previous = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    return previous


def _restore_stdin(previous: list[Any] | None) -> None:
    if previous is not None:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, previous)


def _poll_key(timeout: float) -> str | None:
    """Wait up to ``timeout`` seconds for a keypress; return the character or ``None``."""
    if not sys.stdin.isatty():
        time.sleep(timeout)
        return None
    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if not ready:
        return None
    try:
        return sys.stdin.read(1)
    except OSError:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="refresh interval in seconds (default: 1.0)",
    )
    arguments = parser.parse_args()

    r = shared.publish.connect(socket_timeout=0.5, socket_connect_timeout=0.5)
    last_update = time.monotonic()
    error: str | None = None
    show_help = False

    previous_tty = _setup_stdin()
    try:
        with Live(
            render(r, last_update, error, show_help),
            console=Console(),
            refresh_per_second=4,
            screen=False,
        ) as live:
            while True:
                try:
                    r.ping()
                    error = None
                except redis.exceptions.RedisError as ping_error:
                    error = str(ping_error) or ping_error.__class__.__name__
                live.update(render(r, last_update, error, show_help))
                if error is None:
                    last_update = time.monotonic()
                try:
                    key = _poll_key(arguments.interval)
                except KeyboardInterrupt:
                    break
                if key is None:
                    continue
                if key in ("q", "Q", "\x03"):
                    break
                if key in ("?", "h", "H"):
                    show_help = not show_help
                    live.update(render(r, last_update, error, show_help))
    finally:
        _restore_stdin(previous_tty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
