"""What a Withings account has measured: weight, body composition, blood pressure and the rest.

Read from ``Measure - Getmeas`` of the Withings public API, which answers with one group per
measurement: a weigh-in, a blood pressure reading. An entry of the stream is the newest
value of every metric the account has, each with the time it was measured, and one is
written when a measurement arrives that changes that. The newest entry is therefore the
whole current state, and the stream is the record of every measurement the service saw.

An entry's id is when the service learned of a measurement, which is after a device has
synchronised and up to ten minutes more; ``measured_at`` is when it was taken. A
measurement that arrives late, older than one already known for its metric, changes nothing
and gets no entry: ``backfill_withings.py`` is what puts the past in order.

The login is the service's own. ``withings_login.py`` signs in once, in a browser, and
leaves an access token of three hours and a refresh token of a year in a file of this
user's. Refreshing replaces both, so the file is rewritten here every three hours, under a
lock that the scripts take as well: two refreshes of the same token would leave one of them
with a token that no longer works.

A failure that mends itself -- no network, a rate limit -- publishes nothing. One that
somebody has to mend is published, once, with the reason. Only measurements are published:
the tokens, the user id and the ids of the devices stay in this module.
"""

import contextlib
import datetime
import fcntl
import json
import logging
import os
import pathlib
import time
from collections.abc import Callable, Iterable, Iterator
from typing import Any

import redis
import requests

from jobs import UNREACHABLE, publish

logger = logging.getLogger(__name__)

STREAM = "withings"

AUTHORIZE_URL = "https://account.withings.com/oauth2_user/authorize2"
OAUTH_URL = "https://wbsapi.withings.net/v2/oauth2"
MEASURE_URL = "https://wbsapi.withings.net/measure"
#: Health measurements and nothing else: not the account, not activity or sleep.
SCOPE = "user.metrics"
REQUEST_TIMEOUT = 15

#: A token this close to expiry is replaced before it is used.
EXPIRY_MARGIN = datetime.timedelta(minutes=5)
#: How long a refresh token the endpoint refused is left alone before it is tried once more.
#: Withings does not say which failure is final, so none is treated as final for ever.
RETRY_REFUSED = datetime.timedelta(hours=1)
#: Asked again for this long before the time of the last answer: a group stored in the very
#: second of that answer is not lost, and one seen twice changes nothing.
OVERLAP = 60
#: A page holds a few hundred groups; this is more history than an account has.
MAX_PAGES = 500
#: How far back the stream is read at start for the last reading, past entries that are not.
RESUME_SCAN = 50

#: The measure types Withings documents, by the name a metric has in the payload. The unit is
#: the API's: kg, m, %, mmHg, bpm, degrees Celsius, m/s; docs/notes.md lists them.
METRICS = {
    1: "weight",
    4: "height",
    5: "fat_free_mass",
    6: "fat_ratio",
    8: "fat_mass",
    9: "diastolic",
    10: "systolic",
    11: "heart_rate",
    12: "temperature",
    54: "spo2",
    71: "body_temperature",
    73: "skin_temperature",
    76: "muscle_mass",
    77: "hydration",
    88: "bone_mass",
    91: "pulse_wave_velocity",
    123: "vo2_max",
    130: "atrial_fibrillation",
    135: "qrs_interval",
    136: "pr_interval",
    137: "qt_interval",
    138: "corrected_qt_interval",
    139: "atrial_fibrillation_ppg",
    147: "urinary_ph",
    148: "urine_specific_gravity",
    151: "urinary_nitrites",
    155: "vascular_age",
    167: "nerve_health_score",
    168: "extracellular_water",
    169: "intracellular_water",
    170: "visceral_fat",
    173: "fat_free_mass",
    174: "fat_mass",
    175: "muscle_mass",
    182: "blood_glucose",
    196: "nerve_response_score",
    204: "urinary_ketones",
    205: "urinary_vitamin_c",
    226: "basal_metabolic_rate",
    227: "metabolic_age",
    229: "electrochemical_skin_conductance",
    248: "urinary_calcium",
    249: "urinary_creatinine",
    251: "urinary_calcium_creatinine_ratio",
    302: "spo2_meter",
    303: "heart_rate_meter",
}
#: The types measured once per part of the body. A group holds several of one type, told
#: apart by ``position``, which becomes part of the metric's name: ``muscle_mass_left_arm``.
SEGMENTED = frozenset({173, 174, 175})
POSITIONS = {
    0: "right_wrist",
    1: "left_wrist",
    2: "right_arm",
    3: "left_arm",
    4: "right_foot",
    5: "left_foot",
    6: "between_legs",
    8: "left_side",
    9: "right_side",
    10: "left_leg",
    11: "right_leg",
    12: "torso",
    13: "left_hand",
    14: "right_hand",
}

#: ``attrib`` of a group a device captured without knowing whose it is. It may be somebody
#: else's weight on the same scale.
AMBIGUOUS = 1
#: ``category`` of a real measurement; 2 is a goal the user set.
MEASURED = 1

#: ``status`` values of an answer, as Withings groups them.
AUTHENTICATION_FAILED = frozenset({100, 101, 102, 200, 401})
TOO_MANY_REQUESTS = 601
TIMEOUT = 522

#: The reasons that pass without anybody doing anything, and are therefore not published.
SELF_MENDING = frozenset({"unreachable", "rate_limited"})

#: The newest value of each metric: when it was measured, in seconds, and what it was.
State = dict[str, tuple[int, float]]


class UnavailableError(Exception):
    """There is no measurement to be had, for ``reason``, which is the payload's."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


def call(post: Any, url: str, data: dict[str, Any], token: str | None = None) -> dict[str, Any]:
    """The ``body`` of a successful answer of the API. Raises ``UnavailableError`` for any other.

    Withings reports a failure in the ``status`` of the answer and says little about it on
    purpose, so anything that is not a refused login, a rate limit or a timeout is ``error``.
    """
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = post(url, data=data, headers=headers, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as error:
        raise UnavailableError("unreachable", type(error).__name__) from error
    if response.status_code == 429:
        raise UnavailableError("rate_limited")
    if response.status_code >= 500:
        raise UnavailableError("unreachable", f"HTTP {response.status_code}")
    try:
        answer = response.json()
    except ValueError as error:
        raise UnavailableError("bad_response", f"HTTP {response.status_code} without JSON") from error
    status = answer.get("status") if isinstance(answer, dict) else None
    if not isinstance(status, int) or isinstance(status, bool):
        raise UnavailableError("bad_response", "no status")
    if status == 0:
        body = answer.get("body")
        if not isinstance(body, dict):
            raise UnavailableError("bad_response", "no body")
        return body
    if status in AUTHENTICATION_FAILED:
        raise UnavailableError("login_required", f"status {status}")
    if status == TOO_MANY_REQUESTS:
        raise UnavailableError("rate_limited")
    if status == TIMEOUT:
        raise UnavailableError("unreachable", "status 522")
    raise UnavailableError("error", f"status {status}")


def state_path() -> pathlib.Path:
    """Where the tokens are kept: state the service rewrites, not configuration a person edits."""
    base = pathlib.Path(os.environ.get("XDG_STATE_HOME") or "~/.local/state").expanduser()
    return base / "yths.backend-service" / "withings.json"


class Tokens:
    """The login: an access token, the refresh token that replaces both, and their file."""

    def __init__(
        self, path: pathlib.Path | None = None, post: Any = requests.post, clock: Callable[[], float] = time.time
    ) -> None:
        self.path = path or state_path()
        self.post = post
        self.clock = clock
        #: The refresh token the endpoint last refused, and when: it is not sent again at
        #: every tick, only once ``RETRY_REFUSED`` has passed or the file holds another.
        self.refused: tuple[str, float] | None = None

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """Hold the file against the other processes that refresh: the service and the scripts."""
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.path.with_name(self.path.name + ".lock").open("a", encoding="ascii") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def read(self) -> dict[str, Any] | None:
        """The stored tokens, or ``None`` when there are none that could be used."""
        try:
            with self.path.open(encoding="utf-8") as handle:
                stored = json.load(handle)
        except (OSError, ValueError):
            return None
        if not isinstance(stored, dict):
            return None
        if not all(isinstance(stored.get(key), str) and stored[key] for key in ("access_token", "refresh_token")):
            return None
        return stored

    def store(self, body: dict[str, Any]) -> dict[str, Any]:
        """Keep the tokens of ``body``, the answer to a token request; returns what was stored."""
        access, refresh, lifetime = body.get("access_token"), body.get("refresh_token"), body.get("expires_in")
        if not isinstance(access, str) or not isinstance(refresh, str) or not access or not refresh:
            raise UnavailableError("bad_response", "an answer without tokens")
        seconds = lifetime if isinstance(lifetime, (int, float)) and not isinstance(lifetime, bool) else 0
        stored = {"access_token": access, "refresh_token": refresh, "expires_at": self.clock() + seconds}
        temporary = self.path.with_name(self.path.name + ".tmp")
        # Created 0600 rather than chmod'ed after, and moved into place whole: the tokens are
        # never readable by others, and never half-written where the next read finds them.
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(stored, handle)
        temporary.replace(self.path)
        return stored

    def access_token(self, client_id: str, client_secret: str, *, force: bool = False) -> str:
        """A token the API takes, refreshed first if it is old or ``force`` says it was refused."""
        with self.locked():
            stored = self.read()
            if stored is None:
                raise UnavailableError("login_required", "no tokens; run withings_login.py")
            expires_at = stored.get("expires_at")
            fresh = isinstance(expires_at, (int, float)) and expires_at - EXPIRY_MARGIN.total_seconds() > self.clock()
            if fresh and not force:
                return str(stored["access_token"])
            refresh = stored["refresh_token"]
            if self._refused_lately(refresh):
                raise UnavailableError("login_required", "the refresh token was refused")
            try:
                body = call(
                    self.post,
                    OAUTH_URL,
                    {
                        "action": "requesttoken",
                        "grant_type": "refresh_token",
                        "client_id": client_id,
                        "client_secret": client_secret,
                        "refresh_token": refresh,
                    },
                )
            except UnavailableError as error:
                if error.reason in SELF_MENDING:
                    raise
                self.refused = (refresh, self.clock())
                raise UnavailableError("login_required", f"the refresh token was refused ({error.detail})") from error
            self.refused = None
            return str(self.store(body)["access_token"])

    def _refused_lately(self, refresh: str) -> bool:
        if self.refused is None or self.refused[0] != refresh:
            return False
        return self.clock() - self.refused[1] < RETRY_REFUSED.total_seconds()


def fetch_groups(post: Any, token: str, since: int) -> tuple[list[Any], int | None]:
    """Every measure group stored or changed after ``since``, and the server's time of the answer."""
    groups: list[Any] = []
    answered: int | None = None
    data: dict[str, Any] = {"action": "getmeas", "category": MEASURED, "lastupdate": since}
    for _ in range(MAX_PAGES):
        body = call(post, MEASURE_URL, data, token)
        page = body.get("measuregrps")
        if not isinstance(page, list):
            raise UnavailableError("bad_response", "no measure groups")
        groups.extend(page)
        if answered is None:
            with contextlib.suppress(KeyError, TypeError, ValueError):
                answered = int(body["updatetime"])
        if not body.get("more"):
            return groups, answered
        data = {**data, "offset": body.get("offset")}
    raise UnavailableError("bad_response", "the measure groups do not end")


def fetch(tokens: Tokens, client_id: str, client_secret: str, since: int) -> tuple[list[Any], int | None]:
    """``fetch_groups`` with the login of ``tokens``, renewed where the API asks for that."""
    token = tokens.access_token(client_id, client_secret)
    try:
        return fetch_groups(tokens.post, token, since)
    except UnavailableError as error:
        if error.reason != "login_required":
            raise
        # A token refused before its time, such as one withdrawn in the account: once more
        # with a new one, and if that is refused too, somebody has to sign in.
        token = tokens.access_token(client_id, client_secret, force=True)
        return fetch_groups(tokens.post, token, since)


def _integer(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def metric(measure: dict[str, Any]) -> str | None:
    """The name ``measure`` has in the payload; ``None`` where it cannot be named.

    A type Withings adds after this was written is ``type_<number>``: published under a name
    that says nothing is better than not published.
    """
    kind = _integer(measure.get("type"))
    if kind is None:
        return None
    name = METRICS.get(kind, f"type_{kind}")
    if kind not in SEGMENTED:
        return name
    position = _integer(measure.get("position"))
    if position is None:
        # Under the bare name it would pass for the whole body's.
        return None
    return f"{name}_{POSITIONS.get(position, f'position_{position}')}"


def readings(group: Any) -> tuple[int, dict[str, float]] | None:
    """When ``group`` was measured and what, by metric; ``None`` for a group to leave out."""
    if not isinstance(group, dict) or group.get("attrib") == AMBIGUOUS:
        return None
    if group.get("category", MEASURED) != MEASURED:
        return None
    measured, measures = _integer(group.get("date")), group.get("measures")
    if measured is None or measured <= 0 or not isinstance(measures, list):
        return None
    values: dict[str, float] = {}
    for measure in measures:
        if not isinstance(measure, dict):
            continue
        name, value, unit = metric(measure), _integer(measure.get("value")), _integer(measure.get("unit"))
        if name is None or value is None or unit is None:
            continue
        # The real value is value * 10^unit; rounded to the digits the unit leaves, because
        # 72345 * 10**-3 is 72.34500000000001.
        values[name] = round(value * 10.0**unit, max(0, -unit))
    return (measured, values) if values else None


def replay(state: State, groups: Iterable[Any]) -> Iterator[tuple[int, State]]:
    """Take ``groups`` into ``state``, oldest first; yields each moment that changed it, and
    the state as it then was.

    A value replaces the known one of its metric when it was measured later, or at the same
    time with another result, which is a measurement somebody corrected.
    """
    moments: dict[int, dict[str, float]] = {}
    for group in groups:
        reading = readings(group)
        if reading is not None:
            moments.setdefault(reading[0], {}).update(reading[1])
    for measured in sorted(moments):
        changed = False
        for name, value in moments[measured].items():
            known = state.get(name)
            if known is None or measured > known[0] or (measured == known[0] and value != known[1]):
                state[name] = (measured, value)
                changed = True
        if changed:
            yield measured, dict(state)


def _iso(seconds: int) -> str:
    return datetime.datetime.fromtimestamp(seconds, datetime.UTC).isoformat()


def build_measurement(state: State) -> dict[str, Any]:
    """The ``withings`` payload for ``state``."""
    newest = max((measured for measured, _value in state.values()), default=None)
    return {
        "available": True,
        "measured_at": None if newest is None else _iso(newest),
        "metrics": {
            name: {"value": value, "measured_at": _iso(measured)} for name, (measured, value) in sorted(state.items())
        },
    }


def state_of(measurement: Any) -> State | None:
    """The state a payload was built from; ``None`` for a payload that is not a reading."""
    if not isinstance(measurement, dict) or measurement.get("available") is not True:
        return None
    metrics = measurement.get("metrics")
    if not isinstance(metrics, dict):
        return None
    state: State = {}
    for name, entry in metrics.items():
        try:
            measured = datetime.datetime.fromisoformat(entry["measured_at"])
            state[name] = (int(measured.timestamp()), float(entry["value"]))
        except (KeyError, TypeError, ValueError):
            continue
    return state


def _unavailable(reason: str) -> dict[str, Any]:
    return {"available": False, "reason": reason}


class Sync:
    """Follows the account from where the stream left off, and decides what is published."""

    def __init__(self, tokens: Tokens | None = None) -> None:
        self.tokens = tokens or Tokens()
        #: ``None`` until the stream has been read for what it already holds.
        self.state: State | None = None
        self.since = 0
        #: The newest entry of the stream, so that what it already says is not said again.
        self.published: dict[str, Any] | None = None
        self.last_reason: str | None = None

    def resume(self, r: redis.Redis) -> None:
        """Take up the stream's last reading, so a restart neither repeats nor forgets."""
        state: State | None = None
        published: dict[str, Any] | None = None
        for _entry_id, fields in r.xrevrange(STREAM, count=RESUME_SCAN) or []:
            if not fields:
                continue
            try:
                measurement = json.loads(fields[b"measurement"])
            except (KeyError, ValueError):
                continue
            if not isinstance(measurement, dict):
                continue
            # A backfilled entry says the same as one of the service's would.
            measurement.pop("backfilled", None)
            if published is None:
                published = measurement
            state = state_of(measurement)
            if state is not None:
                break
        self.published = published
        self.state = state or {}
        # Everything stored after the newest measurement known here, late arrivals included.
        self.since = max((measured for measured, _value in self.state.values()), default=0)

    def collect(self, client_id: str | None, client_secret: str | None) -> list[dict[str, Any]]:
        """The readings there are to publish, oldest first. Raises ``UnavailableError``."""
        if self.state is None:
            raise UnavailableError("unreachable", "the stream has not been read yet")
        if not client_id or not client_secret:
            raise UnavailableError("not_configured")
        groups, answered = fetch(self.tokens, client_id, client_secret, self.since)
        first_sync = not self.state
        snapshots = [build_measurement(snapshot) for _measured, snapshot in replay(self.state, groups)]
        if answered is not None:
            self.since = max(self.since, answered - OVERLAP)
        # With nothing known yet the answer is the account's whole history, and only where it
        # ends is news: the rest is the past, which is the backfill's to put in.
        if first_sync or not snapshots:
            return [build_measurement(self.state)]
        return snapshots

    def tick(self, r: redis.Redis, client_id: str | None, client_secret: str | None) -> None:
        if self.state is None:
            try:
                self.resume(r)
            except UNREACHABLE:
                # Without knowing what the stream holds, a write could only repeat it.
                return
        try:
            measurements = self.collect(client_id, client_secret)
        except UnavailableError as error:
            self._log(error.reason, error.detail)
            if error.reason in SELF_MENDING:
                return
            measurements = [_unavailable(error.reason)]
        else:
            self._log(None, "")
        for measurement in measurements:
            if measurement != self.published:
                publish(r, STREAM, measurement)
                self.published = measurement

    def _log(self, reason: str | None, detail: str) -> None:
        if reason == self.last_reason:
            return
        if reason is None:
            logger.info("withings: reading again")
        else:
            level = logging.INFO if reason in SELF_MENDING else logging.WARNING
            logger.log(level, "withings: %s%s", reason, f" ({detail})" if detail else "")
        self.last_reason = reason


_sync = Sync()


def run(r: redis.Redis, client_id: str | None = None, client_secret: str | None = None) -> None:
    _sync.tick(r, client_id, client_secret)
