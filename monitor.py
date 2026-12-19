#!/usr/bin/env python3
"""Run every job in ``jobs/`` on its own schedule, publishing to Redis until interrupted.

Configured through environment variables (``BACKEND_REDIS_*``, ``BACKEND_OBS_*``), which the
systemd unit reads from ``~/.config/backend.env``, and through ``~/.config/credentials.json``
for the secrets. Both are described in docs/install.md.
"""

import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import gi.repository.GLib
import redis
import schedule

from jobs import (
    audio,
    backlight,
    bluetooth,
    broadcast,
    claude_usage,
    location,
    portfolio,
    power_supply,
    updates,
    vpn,
)

logger = logging.getLogger("monitor")

CREDENTIALS_PATH = os.path.expanduser("~/.config/credentials.json")

_job_locks: dict[Callable[..., None], threading.Lock] = {}


def run_threaded(job: Callable[..., None], *args: Any, **kwargs: Any) -> None:
    """Dispatch ``job`` in a daemon thread. If the previous run of the same job is still in
    flight, drop this tick -- a slow job can neither pile up threads nor delay the others."""
    lock = _job_locks.setdefault(job, threading.Lock())
    if not lock.acquire(blocking=False):
        logger.info("skipping %s: previous run still in flight", job.__module__)
        return

    def target() -> None:
        try:
            job(*args, **kwargs)
        except Exception:
            # The scheduler must outlive any one job; the traceback goes to the journal.
            logger.exception("%s raised", job.__module__)
        finally:
            lock.release()

    threading.Thread(target=target, daemon=True, name=job.__module__).start()


def connect_redis() -> redis.Redis:
    return redis.Redis(
        host=os.environ.get("BACKEND_REDIS_HOST", "localhost"),
        port=int(os.environ.get("BACKEND_REDIS_PORT", "6379")),
        db=int(os.environ.get("BACKEND_REDIS_DB", "1")),
        socket_timeout=5,
        socket_connect_timeout=2,
    )


def read_credentials(path: str = CREDENTIALS_PATH) -> dict[str, str]:
    """The credentials file as a dict; empty when it is absent, so every job that needs a
    secret degrades instead of the service refusing to start."""
    try:
        with open(path, encoding="utf-8") as handle:
            credentials = json.load(handle)
    except FileNotFoundError:
        logger.warning("no %s; the location job is disabled", path)
        return {}
    except (OSError, ValueError) as error:
        logger.error("cannot read %s, running without credentials: %s", path, error)
        return {}
    if not isinstance(credentials, dict):
        logger.error("%s is not a JSON object, running without credentials", path)
        return {}
    return credentials


def schedule_jobs(r: redis.Redis, credentials: dict[str, str]) -> None:
    try:
        manager = bluetooth.connect()
    except gi.repository.GLib.Error as error:
        logger.warning("no system D-Bus for BlueZ, the bluetooth job is disabled: %s", error)
    else:
        schedule.every().second.do(run_threaded, bluetooth.run, r=r, manager=manager)

    schedule.every().second.do(run_threaded, power_supply.run, r=r)
    schedule.every().minute.do(run_threaded, power_supply.refresh_tlp)
    schedule.every().second.do(run_threaded, backlight.run, r=r)
    schedule.every().second.do(run_threaded, audio.run, r=r)
    schedule.every().second.do(run_threaded, broadcast.run, r=r, password=credentials.get("OBS_PASSWORD") or None)
    schedule.every(10).seconds.do(run_threaded, vpn.run, r=r)
    schedule.every(30).seconds.do(run_threaded, claude_usage.run, r=r)
    schedule.every(5).minutes.do(run_threaded, portfolio.run, r=r)
    schedule.every().hour.do(run_threaded, updates.run, r=r)
    schedule.every().hour.at(":30").do(run_threaded, location.run, r=r, token=credentials.get("IPINFO_TOKEN"))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    r = connect_redis()
    try:
        r.ping()
    except redis.exceptions.ConnectionError as error:
        # systemd restarts the unit, so a Redis that is still starting is retried.
        logger.error("cannot reach Redis: %s", error)
        return 1

    schedule_jobs(r, read_credentials())
    schedule.run_all()
    try:
        while True:
            try:
                schedule.run_pending()
            except Exception:
                logger.exception("scheduler tick failed")
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("shutting down")
    return 0


if __name__ == "__main__":
    sys.exit(main())
