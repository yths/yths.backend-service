#!/usr/bin/env python3
"""Live TUI showing every key in the configured Redis DB.

Connects with the same environment variables as monitor.py:
    BACKEND_REDIS_HOST (default: localhost)
    BACKEND_REDIS_PORT (default: 6379)
    BACKEND_REDIS_DB   (default: 1)
"""

import argparse
import json
import os
import select
import sys
import termios
import time
import tty
from typing import Any, cast

import redis
import redis.exceptions
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

KEYBINDINGS = [
    ("q", "quit (Ctrl+C also works)"),
    ("?  /  h", "toggle this help"),
]


HOST = os.environ.get("BACKEND_REDIS_HOST", "localhost")
PORT = int(os.environ.get("BACKEND_REDIS_PORT", "6379"))
DB = int(os.environ.get("BACKEND_REDIS_DB", "1"))


def connect() -> redis.Redis:
    pool = redis.ConnectionPool(
        host=HOST,
        port=PORT,
        db=DB,
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
        health_check_interval=30,
    )
    return redis.Redis(connection_pool=pool)


def _decode(value: object) -> str:
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return repr(value)
    return str(value)


def _truncate(text: str, limit: int = 80) -> str:
    text = text.replace("\n", " ")
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def _format_measurement(payload: object) -> str:
    """Render a stream entry the way the qtile widgets consume it."""
    fields = payload if isinstance(payload, dict) else {}
    raw = fields.get(b"measurement")
    if raw is not None:
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _truncate(_decode(raw))
        if isinstance(data, dict):
            if not data:
                return "{}"
            return "  ".join(f"{k}={_truncate(str(v), 40)}" for k, v in data.items())
        return _truncate(json.dumps(data))
    rendered = ", ".join(f"{_decode(k)}={_decode(v)}" for k, v in fields.items())
    return _truncate(rendered) if rendered else "[no fields]"


def _stream_age(eid: object) -> str:
    """Age of a stream entry id ('<ms>-<seq>') as a short human string."""
    try:
        ms = int(str(eid).split("-", 1)[0])
    except ValueError:
        return "?"
    age_s = max(0.0, time.time() - ms / 1000.0)
    if age_s < 1:
        return f"{age_s * 1000:.0f}ms"
    if age_s < 60:
        return f"{age_s:.1f}s"
    if age_s < 3600:
        return f"{age_s / 60:.1f}m"
    if age_s < 86400:
        return f"{age_s / 3600:.1f}h"
    return f"{age_s / 86400:.1f}d"


def peek(r: redis.Redis, key: bytes, ktype: str) -> tuple[str, str, str]:  # noqa: PLR0911 -- one return per Redis type
    """Return (size, age, latest_repr) for a key based on its type."""
    if ktype == "stream":
        try:
            length = r.xlen(key)
            entries = r.xrevrange(key, count=1)
        except redis.exceptions.RedisError as e:
            return ("?", "—", f"[stream error: {e}]")
        if not entries:
            return (str(length), "—", "[empty]")
        eid, payload = entries[0]
        eid_str = _decode(eid)
        return (str(length), _stream_age(eid_str), f"{eid_str}  {_format_measurement(payload)}")

    if ktype == "string":
        value = r.get(key)
        if value is None:
            return ("0", "—", "[nil]")
        return (str(len(value)), "—", _truncate(_decode(value)))

    if ktype == "list":
        length = r.llen(key)
        head = r.lrange(key, 0, 0)
        preview = _truncate(_decode(head[0])) if head else "[empty]"
        return (str(length), "—", preview)

    if ktype == "hash":
        length = r.hlen(key)
        _, fields = r.hscan(key, count=3)
        items = list(fields.items())[:3] if isinstance(fields, dict) else []
        preview = ", ".join(f"{_decode(k)}={_truncate(_decode(v), 30)}" for k, v in items)
        if length > len(items):
            preview = preview + f", … (+{length - len(items)})"
        return (str(length), "—", preview or "[empty]")

    if ktype == "set":
        length = r.scard(key)
        members = list(r.sscan_iter(key, count=3))[:3]
        preview = ", ".join(_decode(m) for m in members)
        return (str(length), "—", preview or "[empty]")

    if ktype == "zset":
        length = r.zcard(key)
        members = cast("list[tuple[bytes, float]]", r.zrange(key, 0, 2, withscores=True))
        preview = ", ".join(f"{_decode(m)}={s}" for m, s in members)
        return (str(length), "—", preview or "[empty]")

    return ("?", "—", f"[unknown type: {ktype}]")


def scan_keys(r: redis.Redis) -> list[bytes]:
    return sorted(r.scan_iter(match="*", count=200))


def _help_panel() -> Panel:
    text = Text()
    for i, (key, desc) in enumerate(KEYBINDINGS):
        if i:
            text.append("\n")
        text.append(key, style="bold cyan")
        text.append(f"  {desc}", style="dim")
    return Panel(text, title="keys", border_style="dim", expand=False)


def render(r: redis.Redis, last_update_ts: float, error: str | None, show_help: bool = False) -> Table | Group:
    title = f"Redis @ {HOST}:{PORT} db={DB}"
    if error:
        caption = f"[red]error:[/red] {error}   ·   press ? for help"
    else:
        delta = time.monotonic() - last_update_ts
        caption = f"updated {delta:.1f}s ago   ·   press ? for help"

    table = Table(title=title, caption=caption, expand=True)
    table.add_column("key", style="cyan", no_wrap=True)
    table.add_column("type", style="magenta", no_wrap=True)
    table.add_column("size", justify="right", style="green", no_wrap=True)
    table.add_column("age", justify="right", style="yellow", no_wrap=True)
    table.add_column("latest", overflow="fold")

    def _wrap(t: Table) -> Table | Group:
        return Group(t, _help_panel()) if show_help else t

    if error:
        return _wrap(table)

    try:
        keys = scan_keys(r)
    except redis.exceptions.RedisError as e:
        table.caption = f"[red]scan error:[/red] {e}   ·   press ? for help"
        return _wrap(table)

    if not keys:
        table.add_row("—", "—", "—", "—", Text("(db is empty)", style="dim"))
        return _wrap(table)

    for key in keys:
        try:
            ktype = _decode(r.type(key))
        except redis.exceptions.RedisError as e:
            table.add_row(_decode(key), "?", "?", "—", f"[type error: {e}]")
            continue
        try:
            size, age, latest = peek(r, key, ktype)
        except redis.exceptions.RedisError as e:
            size, age, latest = "?", "—", f"[peek error: {e}]"
        table.add_row(_decode(key), ktype, size, age, latest)

    return _wrap(table)


def _setup_stdin() -> list[Any] | None:
    if not sys.stdin.isatty():
        return None
    old = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    return old


def _restore_stdin(old: list[Any] | None) -> None:
    if old is not None:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)


def _poll_key(timeout: float) -> str | None:
    """Wait up to `timeout` seconds for a key press; return the char or None."""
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="refresh interval in seconds (default: 1.0)",
    )
    args = parser.parse_args()

    console = Console()
    r = connect()
    last_update = time.monotonic()
    error = None
    show_help = False

    old_tty = _setup_stdin()
    try:
        initial = render(r, last_update, error, show_help)
        with Live(initial, console=console, refresh_per_second=4, screen=False) as live:
            while True:
                try:
                    r.ping()
                    error = None
                except redis.exceptions.RedisError as e:
                    error = str(e) or e.__class__.__name__
                live.update(render(r, last_update, error, show_help))
                if error is None:
                    last_update = time.monotonic()
                try:
                    key = _poll_key(args.interval)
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
        _restore_stdin(old_tty)


if __name__ == "__main__":
    main()
