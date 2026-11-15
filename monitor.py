import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time

import gi.repository.Gio
import redis
import requests
import schedule
import obsws_python

import claude_usage
import power_status
import subprocess_safe
import update_count


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger("obsws_python").setLevel(logging.CRITICAL)

OBS_HOST = os.environ.get("BACKEND_OBS_HOST", "localhost")
OBS_PORT = int(os.environ.get("BACKEND_OBS_PORT", 4455))

# Cap each stream at roughly 24h of 1Hz data so redis memory stays bounded.
STREAM_MAXLEN = 86400

_job_locks = {}


def run_threaded(job_func, *args, **kwargs):
    """Dispatch `job_func` in a daemon thread. If a previous invocation of
    the same function is still running, drop this tick — that way a slow job
    cannot pile up overlapping threads or block faster jobs."""
    lock = _job_locks.setdefault(job_func, threading.Lock())
    if not lock.acquire(blocking=False):
        logging.info("skipping %s: previous run still in flight", job_func.__name__)
        return

    def target():
        try:
            job_func(*args, **kwargs)
        except Exception:
            logging.exception("%s raised", job_func.__name__)
        finally:
            lock.release()

    threading.Thread(target=target, daemon=True).start()


def job_stream(r, host=OBS_HOST, port=OBS_PORT, password=None):
    obs_running = False
    streaming = False
    try:
        if password is None:
            client = obsws_python.ReqClient(host=host, port=port, timeout=3)
        else:
            client = obsws_python.ReqClient(
                host=host, port=port, password=password, timeout=3,
            )
        status = client.get_stream_status()
        client.disconnect()
        obs_running = True
        streaming = status.output_active
    except (ConnectionRefusedError, OSError, TimeoutError):
        pass
    r.xadd(
        "stream",
        {"measurement": json.dumps({"streaming": streaming, "obs": obs_running})},
        maxlen=STREAM_MAXLEN, approximate=True,
    )


def vpn_connected():
    """Whether a NordVPN tunnel is up. /sys/class/net/<iface> is the kernel's view of the
    link, so it can't drift with CLI format changes or transient daemon errors. nordlynx
    is the default NordLynx (WireGuard) tunnel; nordtun is the OpenVPN one."""
    return any(os.path.exists(f"/sys/class/net/{n}") for n in ("nordlynx", "nordtun"))


def job_location(r, token=None):
    # Composite payload — a partial result would mislead consumers, so this
    # job is the one exception to the "always xadd" rule: skip on error.
    if token is None:
        return
    try:
        response = requests.get(f"https://ipinfo.io?token={token}", timeout=5)
        data = response.json()
        longitude = float(data["loc"].split(",")[1])
        latitude = float(data["loc"].split(",")[0])

        ip_address = data["ip"]
        timezone = data["timezone"]
        # ipinfo geolocates the public IP, which behind a VPN is the exit server's. Recorded
        # so a client can tell "where this machine is" from "where its traffic leaves".
        via_vpn = vpn_connected()

        response = requests.get(
            f"https://api.sunrisesunset.io/json?lat={latitude}&lng={longitude}&timezone={timezone}&time_format=24",
            timeout=5,
        )
        data = response.json()
        sunrise = data["results"]["sunrise"]
        sunset = data["results"]["sunset"]

        r.xadd(
            "location",
            {
                "measurement": json.dumps(
                    {
                        "latitude": latitude,
                        "longitude": longitude,
                        "ip_address": ip_address,
                        "timezone": timezone,
                        "sunrise": sunrise,
                        "sunset": sunset,
                        "vpn": via_vpn,
                    }
                )
            },
            maxlen=STREAM_MAXLEN, approximate=True,
        )
    except (requests.exceptions.RequestException, ValueError, KeyError):
        logging.exception("job_location failed")


def _detect_active_sink():
    """Return the description of the sink currently producing audio.

    Prefers the default sink if it is RUNNING; otherwise any RUNNING sink;
    otherwise the default sink (so the widget has somewhere sensible to land
    when audio resumes). Returns None if pactl is unavailable or the output
    cannot be parsed.
    """
    try:
        sinks_raw = subprocess_safe.run(
            ["pactl", "--format=json", "list", "sinks"], timeout=5,
        )
        sinks = json.loads(sinks_raw.stdout)
        default = subprocess_safe.run(
            ["pactl", "get-default-sink"], timeout=5,
        ).stdout.strip()
    except (subprocess.SubprocessError, ValueError):
        return None

    by_name = {s.get("name"): s for s in sinks if isinstance(s, dict)}
    running = [s for s in sinks if isinstance(s, dict) and s.get("state") == "RUNNING"]

    chosen = None
    if default in by_name and by_name[default].get("state") == "RUNNING":
        chosen = by_name[default]
    elif running:
        chosen = running[0]
    elif default in by_name:
        chosen = by_name[default]

    if chosen is None:
        return None
    return chosen.get("description")


def job_audio(r):
    muted = False
    volume = 0
    try:
        result = subprocess_safe.run(
            ["pactl", "get-sink-mute", "@DEFAULT_SINK@"], timeout=5,
        )
        result.check_returncode()
        muted = result.stdout.strip().split(" ")[-1] == "yes"
        result = subprocess_safe.run(
            ["pactl", "get-sink-volume", "@DEFAULT_SINK@"], timeout=5,
        )
        result.check_returncode()
        percentage = result.stdout.partition("/")[2].partition("/")[0].strip()
        if not percentage.endswith("%"):
            raise ValueError(f"unexpected pactl volume output: {result.stdout!r}")
        volume = int(percentage.removesuffix("%"))
    except subprocess.CalledProcessError as error:
        logging.warning("job_audio failed: %s: %s", error, error.stderr.strip())
    except (subprocess.SubprocessError, ValueError) as error:
        logging.warning("job_audio failed: %s", error)
    measurement = {"muted": muted, "volume": volume}
    active_sink = _detect_active_sink()
    if active_sink:
        measurement["active_sink"] = active_sink
    r.xadd(
        "audio",
        {"measurement": json.dumps(measurement)},
        maxlen=STREAM_MAXLEN, approximate=True,
    )


def job_updates(r):
    outstanding_updates = 0
    try:
        outstanding_updates = update_count.count_outstanding_updates()
    except OSError:
        logging.exception("job_updates failed")
    r.xadd(
        "updates",
        {"measurement": json.dumps({"outstanding_updates": outstanding_updates})},
        maxlen=STREAM_MAXLEN, approximate=True,
    )


def job_bluetooth(r, manager):
    connected_devices = set()
    try:
        objects = manager.GetManagedObjects()
    except gi.repository.GLib.Error:
        objects = dict()
    for path, data in objects.items():
        status = data.get("org.bluez.Device1", {}).get("Connected", False)
        if status:
            address = data.get("org.bluez.Device1", {}).get("Address", "Unknown")
            capacity = data.get("org.bluez.Battery1", {}).get(
                "Percentage", "Unknown"
            )
            connected_devices.add((address, capacity))
    r.xadd(
        "bluetooth",
        {
            "measurement": json.dumps(
                {
                    device: {"capacity": capacity}
                    for device, capacity in connected_devices
                }
            )
        },
        maxlen=STREAM_MAXLEN, approximate=True,
    )


#: The last ``tlp-stat -s`` reading, refreshed by ``job_tlp``. Kept apart from the 1 Hz
#: power_supply job because spawning tlp-stat every second would cost more than the
#: profile it reports ever changes.
_tlp_status = None


def job_tlp():
    global _tlp_status
    _tlp_status = power_status.read_tlp_status()


def job_powersupply(r):
    try:
        grid, batteries = power_status.read_batteries()
    except OSError:
        logging.exception("job_powersupply failed")
        grid, batteries = True, {}
    r.xadd(
        "power_supply",
        {"measurement": json.dumps({"grid": grid, "batteries": batteries, "tlp": _tlp_status})},
        maxlen=STREAM_MAXLEN, approximate=True,
    )


def job_vpn(r):
    connected = vpn_connected()
    country = ""
    city = ""

    # Country/city aren't exposed via /sys, so call the CLI only when the
    # link is actually up — most ticks skip the subprocess entirely.
    if connected and shutil.which("nordvpn") is not None:
        try:
            result = subprocess_safe.run(
                ["nordvpn", "status"], timeout=5,
            )
            for line in result.stdout.strip().split("\n"):
                if line.startswith("Country:"):
                    country = line.split(":", 1)[1].strip()
                elif line.startswith("City:"):
                    city = line.split(":", 1)[1].strip()
        except subprocess.SubprocessError:
            logging.exception("job_vpn failed")

    r.xadd(
        "vpn",
        {"measurement": json.dumps({"connected": connected, "country": country, "city": city})},
        maxlen=STREAM_MAXLEN, approximate=True,
    )


def job_claude_usage(r):
    # Claude Code rewrites ~/.claude.json while it runs, so an unparseable file is usually a
    # torn read rather than an outage: skip the tick and let the previous entry stand.
    try:
        config = claude_usage.read_config()
    except (OSError, ValueError):
        logging.warning("job_claude_usage: could not read the Claude Code config; skipping")
        return
    r.xadd(
        "claude_usage",
        {"measurement": json.dumps(claude_usage.build_measurement(config))},
        maxlen=STREAM_MAXLEN, approximate=True,
    )


if __name__ == "__main__":
    try:
        r = redis.Redis(
            host=os.environ.get("BACKEND_REDIS_HOST", "localhost"),
            port=int(os.environ.get("BACKEND_REDIS_PORT", 6379)),
            db=int(os.environ.get("BACKEND_REDIS_DB", 1)),
            socket_timeout=5,
            socket_connect_timeout=2,
            retry_on_timeout=True,
        )
        r.ping()
    except redis.exceptions.ConnectionError:
        sys.exit(1)

    manager = gi.repository.Gio.DBusProxy.new_for_bus_sync(
        bus_type=gi.repository.Gio.BusType.SYSTEM,
        name="org.bluez",
        object_path="/",
        interface_name="org.freedesktop.DBus.ObjectManager",
        flags=gi.repository.Gio.DBusProxyFlags.NONE,
        info=None,
        cancellable=None,
    )

    try:
        with open(os.path.expanduser("~/.config/credentials.json")) as input_handle:
            credentials = json.load(input_handle)
    except FileNotFoundError:
        credentials = {}

    schedule.every().second.do(run_threaded, job_bluetooth, r=r, manager=manager)
    schedule.every().minute.do(run_threaded, job_tlp)
    schedule.every().second.do(run_threaded, job_powersupply, r=r)
    schedule.every().hour.do(run_threaded, job_updates, r=r)
    schedule.every().hour.at(":30").do(
        run_threaded, job_location, r=r, token=credentials.get("IPINFO_TOKEN")
    )
    schedule.every().second.do(run_threaded, job_audio, r=r)
    schedule.every().second.do(
        run_threaded, job_stream,
        r=r, password=(credentials.get("OBS_PASSWORD") or None),
    )
    schedule.every(10).seconds.do(run_threaded, job_vpn, r=r)
    schedule.every(30).seconds.do(run_threaded, job_claude_usage, r=r)

    schedule.run_all()
    try:
        while True:
            try:
                schedule.run_pending()
            except Exception:
                logging.exception("scheduler tick failed")
            time.sleep(1)
    except KeyboardInterrupt:
        logging.info("shutting down")
