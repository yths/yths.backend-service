import json
import pathlib
import stat
from typing import Any, cast
from unittest.mock import Mock

import pytest
import redis.exceptions
import requests

from jobs import withings

#: 2027-01-15T08:00:00Z, and the two mornings after.
FIRST, SECOND, THIRD = 1800000000, 1800086400, 1800172800

WEIGHT, FAT_RATIO, SYSTOLIC, SEGMENT_MUSCLE = 1, 6, 10, 175


def measure(kind: Any, value: Any, unit: Any = -3, **more: Any) -> dict[str, Any]:
    return {"value": value, "type": kind, "unit": unit, "algo": 0, "fm": 131, **more}


def group(date: Any, *measures: Any, **more: Any) -> dict[str, Any]:
    """A measure group in the shape ``Measure - Getmeas`` documents it."""
    return {
        "grpid": 12,
        "attrib": 0,
        "date": date,
        "created": date,
        "modified": date,
        "category": 1,
        "deviceid": "device-1",
        "hash_deviceid": "hash-of-device-1",
        "measures": list(measures),
        "model": "Body+",
        **more,
    }


def weigh_in(date: int, grams: int = 70250) -> dict[str, Any]:
    return group(date, measure(WEIGHT, grams))


class Response:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code

    def json(self) -> Any:
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def answer(**body: Any) -> Response:
    return Response({"status": 0, "body": body})


def failure(status: int) -> Response:
    return Response({"status": status, "body": {}, "error": "said as little as Withings says"})


def measured(*groups: Any, updatetime: int = THIRD, **more: Any) -> Response:
    return answer(updatetime=updatetime, timezone="Europe/Berlin", measuregrps=list(groups), **more)


def tokens_answer(number: int = 2) -> Response:
    return answer(
        userid="user-1",
        access_token=f"access-{number}",
        refresh_token=f"refresh-{number}",
        expires_in=10800,
        scope="user.metrics",
        token_type="Bearer",
    )


class Api:
    """The two endpoints: answers what it was told to, in order, and keeps what it was sent."""

    def __init__(self) -> None:
        self.answers: dict[str, list[Response | Exception]] = {withings.OAUTH_URL: [], withings.MEASURE_URL: []}
        self.sent: list[tuple[str, dict[str, Any], dict[str, str]]] = []

    def __call__(self, url: str, *, data: dict[str, Any], headers: dict[str, str], timeout: float) -> Response:
        assert timeout == withings.REQUEST_TIMEOUT
        self.sent.append((url, data, headers))
        if not self.answers[url]:
            pytest.fail(f"an unexpected request to {url}: {data.get('action')}")
        reply = self.answers[url].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def measures(self, *replies: Any) -> None:
        self.answers[withings.MEASURE_URL].extend(replies)

    def oauth(self, *replies: Any) -> None:
        self.answers[withings.OAUTH_URL].extend(replies)

    def asked(self, url: str) -> list[dict[str, Any]]:
        return [data for sent, data, _headers in self.sent if sent == url]


class Clock:
    def __init__(self) -> None:
        self.now = float(THIRD)

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def api() -> Api:
    return Api()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def tokens(tmp_path: pathlib.Path, api: Api, clock: Clock) -> withings.Tokens:
    """A login that is good for three more hours."""
    login = withings.Tokens(tmp_path / "state" / "withings.json", post=api, clock=clock)
    with login.locked():
        login.store({"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 10800})
    return login


def reasons(error: pytest.ExceptionInfo[withings.UnavailableError]) -> str:
    return error.value.reason


# --- an answer of the API ---------------------------------------------------------------


def test_the_body_of_a_successful_answer_is_returned(api: Api) -> None:
    api.measures(answer(measuregrps=[]))
    assert withings.call(api, withings.MEASURE_URL, {"action": "getmeas"}, "access-1") == {"measuregrps": []}
    assert api.sent == [(withings.MEASURE_URL, {"action": "getmeas"}, {"Authorization": "Bearer access-1"})]


# Withings answers a refused request with HTTP 200 and says what happened in ``status``.
# Read by the HTTP code alone, a login that has ended is an answer without measurements.
@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, "login_required"),
        (100, "login_required"),
        (601, "rate_limited"),
        (522, "unreachable"),
        (2554, "error"),
        (293, "error"),
    ],
)
def test_a_status_that_is_not_success_is_the_reason_there_is_no_answer(api: Api, status: int, reason: str) -> None:
    api.measures(failure(status))
    with pytest.raises(withings.UnavailableError) as error:
        withings.call(api, withings.MEASURE_URL, {})
    assert reasons(error) == reason


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (requests.ConnectionError("no route"), "unreachable"),
        (requests.Timeout("too slow"), "unreachable"),
        (Response({}, status_code=503), "unreachable"),
        (Response({}, status_code=429), "rate_limited"),
        (Response(ValueError("not JSON")), "bad_response"),
        (Response({"body": {}}), "bad_response"),
        (Response({"status": True, "body": {}}), "bad_response"),
        (Response({"status": 0}), "bad_response"),
        (Response([1, 2]), "bad_response"),
    ],
)
def test_an_answer_that_is_none_is_the_reason_too(api: Api, reply: Any, reason: str) -> None:
    api.measures(reply)
    with pytest.raises(withings.UnavailableError) as error:
        withings.call(api, withings.MEASURE_URL, {})
    assert reasons(error) == reason


# What an error says goes to the journal. A requests error can quote the request it was
# for, and the request holds the client secret and the refresh token.
def test_a_failed_request_is_described_without_what_was_sent(api: Api) -> None:
    api.oauth(requests.ConnectionError("POST client_secret=app-secret&refresh_token=refresh-1 failed"))
    with pytest.raises(withings.UnavailableError) as error:
        withings.call(api, withings.OAUTH_URL, {"client_secret": "app-secret", "refresh_token": "refresh-1"})
    assert "app-secret" not in str(error.value)
    assert "refresh-1" not in str(error.value)


# --- the login --------------------------------------------------------------------------


# The file is a year's access to somebody's health measurements.
def test_the_tokens_are_readable_by_their_owner_alone(tokens: withings.Tokens) -> None:
    assert stat.S_IMODE(tokens.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(tokens.path.parent.stat().st_mode) == 0o700
    assert not tokens.path.with_name("withings.json.tmp").exists()


@pytest.mark.parametrize("content", ["", "{not json", "[1, 2]", '{"access_token": "a"}', '{"refresh_token": ""}'])
def test_a_file_without_both_tokens_is_no_login(tmp_path: pathlib.Path, content: str) -> None:
    path = tmp_path / "withings.json"
    path.write_text(content, encoding="utf-8")
    assert withings.Tokens(path).read() is None


def test_without_a_login_nothing_is_asked(tmp_path: pathlib.Path, api: Api) -> None:
    login = withings.Tokens(tmp_path / "withings.json", post=api)
    with pytest.raises(withings.UnavailableError) as error:
        login.access_token("app", "app-secret")
    assert reasons(error) == "login_required"
    assert api.sent == []


def test_a_token_that_is_still_good_is_used_as_it_is(tokens: withings.Tokens, api: Api) -> None:
    assert tokens.access_token("app", "app-secret") == "access-1"
    assert api.sent == []


# A refresh replaces the refresh token as well. Keeping the old one works for eight hours
# and then never again, which is a service that needs a new sign-in every day.
def test_an_old_token_is_replaced_and_both_new_ones_are_kept(tokens: withings.Tokens, api: Api, clock: Clock) -> None:
    clock.now += 10800 - 60
    api.oauth(tokens_answer(2))

    assert tokens.access_token("app", "app-secret") == "access-2"

    assert api.asked(withings.OAUTH_URL) == [
        {
            "action": "requesttoken",
            "grant_type": "refresh_token",
            "client_id": "app",
            "client_secret": "app-secret",
            "refresh_token": "refresh-1",
        }
    ]
    stored = tokens.read()
    assert stored is not None
    assert (stored["access_token"], stored["refresh_token"]) == ("access-2", "refresh-2")
    assert stored["expires_at"] == clock.now + 10800


def test_a_token_the_api_refused_is_replaced_before_its_time(tokens: withings.Tokens, api: Api) -> None:
    api.oauth(tokens_answer(2))
    assert tokens.access_token("app", "app-secret", force=True) == "access-2"


# The service and the scripts each refresh. One that kept the tokens in memory would go on
# with a refresh token the other has already spent.
def test_a_token_another_process_refreshed_is_the_one_used(tokens: withings.Tokens, api: Api, clock: Clock) -> None:
    other = withings.Tokens(tokens.path, post=api, clock=clock)
    api.oauth(tokens_answer(2))
    other.access_token("app", "app-secret", force=True)

    assert tokens.access_token("app", "app-secret") == "access-2"
    assert len(api.asked(withings.OAUTH_URL)) == 1


# A refused refresh token stays refused, and the job runs every ten minutes.
def test_a_refused_refresh_token_is_not_sent_again_at_every_run(
    tokens: withings.Tokens, api: Api, clock: Clock
) -> None:
    clock.now += 10800
    api.oauth(failure(401))
    for _ in range(3):
        with pytest.raises(withings.UnavailableError) as error:
            tokens.access_token("app", "app-secret")
        assert reasons(error) == "login_required"
        clock.now += 600

    assert len(api.asked(withings.OAUTH_URL)) == 1


# Withings does not say which refusal is final. One that was not would otherwise end the
# stream until somebody noticed.
def test_a_refused_refresh_token_is_tried_once_more_after_an_hour(
    tokens: withings.Tokens, api: Api, clock: Clock
) -> None:
    clock.now += 10800
    api.oauth(failure(503), tokens_answer(2))
    with pytest.raises(withings.UnavailableError):
        tokens.access_token("app", "app-secret")

    clock.now += withings.RETRY_REFUSED.total_seconds()

    assert tokens.access_token("app", "app-secret") == "access-2"


def test_a_new_sign_in_is_used_at_once(tokens: withings.Tokens, api: Api, clock: Clock) -> None:
    clock.now += 10800
    api.oauth(failure(401))
    with pytest.raises(withings.UnavailableError):
        tokens.access_token("app", "app-secret")

    with tokens.locked():
        tokens.store({"access_token": "access-9", "refresh_token": "refresh-9", "expires_in": 10800})

    assert tokens.access_token("app", "app-secret") == "access-9"


# No network at the moment of a refresh says nothing about the login.
@pytest.mark.parametrize("reply", [requests.ConnectionError("down"), failure(601)])
def test_a_refresh_that_could_not_be_asked_is_not_a_refusal(
    tokens: withings.Tokens, api: Api, clock: Clock, reply: Any
) -> None:
    clock.now += 10800
    api.oauth(reply, tokens_answer(2))
    with pytest.raises(withings.UnavailableError) as error:
        tokens.access_token("app", "app-secret")
    assert reasons(error) in withings.SELF_MENDING

    assert tokens.access_token("app", "app-secret") == "access-2"


def test_an_answer_without_tokens_leaves_the_login_as_it_was(tokens: withings.Tokens, api: Api, clock: Clock) -> None:
    clock.now += 10800
    api.oauth(answer(userid="user-1"))
    with pytest.raises(withings.UnavailableError):
        tokens.access_token("app", "app-secret")

    stored = tokens.read()
    assert stored is not None
    assert (stored["access_token"], stored["refresh_token"]) == ("access-1", "refresh-1")


# --- asking for measurements ------------------------------------------------------------


def test_the_groups_changed_since_a_time_are_asked_for(api: Api) -> None:
    api.measures(measured(weigh_in(FIRST), updatetime=SECOND))

    assert withings.fetch_groups(api, "access-1", FIRST) == ([weigh_in(FIRST)], SECOND)

    assert api.sent == [
        (
            withings.MEASURE_URL,
            {"action": "getmeas", "category": 1, "lastupdate": FIRST},
            {"Authorization": "Bearer access-1"},
        )
    ]


# A long history comes in pages. Read as one page, the backfill ends where the first does.
def test_every_page_of_an_answer_is_read(api: Api) -> None:
    api.measures(
        measured(weigh_in(FIRST), updatetime=THIRD, more=1, offset=200),
        measured(weigh_in(SECOND), updatetime=THIRD + 5, more=0, offset=0),
    )

    groups, answered = withings.fetch_groups(api, "access-1", 0)

    assert groups == [weigh_in(FIRST), weigh_in(SECOND)]
    assert [data.get("offset") for data in api.asked(withings.MEASURE_URL)] == [None, 200]
    # The first page's time: a group stored while the later pages were read is asked for again.
    assert answered == THIRD


def test_pages_that_do_not_end_are_given_up(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(withings, "MAX_PAGES", 3)
    api.measures(*[measured(weigh_in(FIRST), more=1, offset=1) for _ in range(3)])
    with pytest.raises(withings.UnavailableError) as error:
        withings.fetch_groups(api, "access-1", 0)
    assert reasons(error) == "bad_response"


def test_an_answer_without_groups_is_not_an_account_without_measurements(api: Api) -> None:
    api.measures(answer(updatetime=THIRD))
    with pytest.raises(withings.UnavailableError) as error:
        withings.fetch_groups(api, "access-1", 0)
    assert reasons(error) == "bad_response"


# An access token can be withdrawn in the account before its three hours are over.
def test_a_token_refused_with_the_measurements_is_replaced_and_the_question_repeated(
    tokens: withings.Tokens, api: Api
) -> None:
    api.measures(failure(401), measured(weigh_in(FIRST)))
    api.oauth(tokens_answer(2))

    groups, _answered = withings.fetch(tokens, "app", "app-secret", 0)

    assert groups == [weigh_in(FIRST)]
    assert [headers["Authorization"] for _url, _data, headers in api.sent if _url == withings.MEASURE_URL] == [
        "Bearer access-1",
        "Bearer access-2",
    ]


def test_a_new_token_refused_as_well_needs_a_sign_in(tokens: withings.Tokens, api: Api) -> None:
    api.measures(failure(401), failure(401))
    api.oauth(tokens_answer(2))
    with pytest.raises(withings.UnavailableError) as error:
        withings.fetch(tokens, "app", "app-secret", 0)
    assert reasons(error) == "login_required"


# --- what a group says ------------------------------------------------------------------


# The API sends an integer and a power of ten. 72345 * 10**-3 is 72.34500000000001.
@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [(72345, -3, 72.345), (7025, -2, 70.25), (118, 0, 118.0), (12, 1, 120.0), (-5, -1, -0.5)],
)
def test_a_value_is_scaled_by_its_unit(value: int, unit: int, expected: float) -> None:
    assert withings.readings(group(FIRST, measure(WEIGHT, value, unit))) == (FIRST, {"weight": expected})


def test_a_group_is_read_by_metric() -> None:
    reading = withings.readings(group(FIRST, measure(WEIGHT, 70250), measure(FAT_RATIO, 21400)))
    assert reading == (FIRST, {"weight": 70.25, "fat_ratio": 21.4})


# Withings adds measure types. One this module has no name for is a measurement all the same.
def test_a_type_without_a_name_is_published_by_its_number() -> None:
    assert withings.readings(group(FIRST, measure(999, 5, 0))) == (FIRST, {"type_999": 5.0})


# A body scan answers one type several times, once per limb. Under one name the last
# limb read would be the body's muscle mass.
def test_a_value_per_part_of_the_body_is_named_for_the_part() -> None:
    reading = withings.readings(
        group(
            FIRST,
            measure(SEGMENT_MUSCLE, 3100, position=3),
            measure(SEGMENT_MUSCLE, 3200, position=2),
            measure(SEGMENT_MUSCLE, 900, position=7),
            measure(SEGMENT_MUSCLE, 800),
        )
    )
    assert reading == (
        FIRST,
        {"muscle_mass_left_arm": 3.1, "muscle_mass_right_arm": 3.2, "muscle_mass_position_7": 0.9},
    )


# A scale shared by a household cannot always tell who stood on it.
def test_a_measurement_that_may_be_somebody_else_s_is_left_out() -> None:
    assert withings.readings(group(FIRST, measure(WEIGHT, 70250), attrib=1)) is None


def test_a_goal_is_not_a_measurement() -> None:
    assert withings.readings(group(FIRST, measure(WEIGHT, 65000), category=2)) is None


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "group",
        group(None, measure(WEIGHT, 70250)),
        group("1800000000", measure(WEIGHT, 70250)),
        group(0, measure(WEIGHT, 70250)),
        group(FIRST),
        {"date": FIRST, "measures": "none"},
        group(FIRST, measure(WEIGHT, "70250")),
        group(FIRST, measure(WEIGHT, True)),
        group(FIRST, measure(WEIGHT, 70250, None)),
        group(FIRST, measure(None, 70250)),
        group(FIRST, "measure"),
    ],
)
def test_a_group_that_cannot_be_read_is_left_out(bad: Any) -> None:
    assert withings.readings(bad) is None


# --- from groups to the state -----------------------------------------------------------


def test_each_measurement_that_changes_what_is_known_is_a_moment_oldest_first() -> None:
    state: withings.State = {}
    groups = [group(SECOND, measure(SYSTOLIC, 118, 0)), weigh_in(THIRD, 70100), weigh_in(FIRST, 70250)]

    moments = list(withings.replay(state, groups))

    assert moments == [
        (FIRST, {"weight": (FIRST, 70.25)}),
        (SECOND, {"weight": (FIRST, 70.25), "systolic": (SECOND, 118.0)}),
        (THIRD, {"weight": (THIRD, 70.1), "systolic": (SECOND, 118.0)}),
    ]
    assert state == moments[-1][1]


# Each moment is handed over to be published later; one object for all of them would make
# every entry of a backfill the account's last state.
def test_a_moment_is_not_changed_by_the_ones_after_it() -> None:
    first, _second = list(withings.replay({}, [weigh_in(FIRST, 70250), weigh_in(SECOND, 70100)]))
    assert first[1] == {"weight": (FIRST, 70.25)}


# A scale that was offline hands over last week's weigh-ins today.
def test_a_measurement_older_than_the_one_known_changes_nothing() -> None:
    state: withings.State = {"weight": (SECOND, 70.1)}
    assert list(withings.replay(state, [weigh_in(FIRST, 70250)])) == []
    assert state == {"weight": (SECOND, 70.1)}


# The service asks again from a minute before the last answer, so it sees groups twice.
def test_a_measurement_seen_twice_changes_nothing() -> None:
    state: withings.State = {"weight": (FIRST, 70.25)}
    assert list(withings.replay(state, [weigh_in(FIRST, 70250)])) == []


def test_a_measurement_that_was_corrected_replaces_the_one_known() -> None:
    state: withings.State = {"weight": (FIRST, 70.25)}
    assert list(withings.replay(state, [weigh_in(FIRST, 70300)])) == [(FIRST, {"weight": (FIRST, 70.3)})]


def test_two_groups_of_one_second_are_one_moment() -> None:
    groups = [weigh_in(FIRST), group(FIRST, measure(FAT_RATIO, 21400))]
    assert list(withings.replay({}, groups)) == [(FIRST, {"weight": (FIRST, 70.25), "fat_ratio": (FIRST, 21.4)})]


# --- the payload ------------------------------------------------------------------------


def test_the_state_becomes_the_payload() -> None:
    assert withings.build_measurement({"weight": (SECOND, 70.1), "systolic": (FIRST, 118.0)}) == {
        "available": True,
        "measured_at": "2027-01-16T08:00:00+00:00",
        "metrics": {
            "systolic": {"value": 118.0, "measured_at": "2027-01-15T08:00:00+00:00"},
            "weight": {"value": 70.1, "measured_at": "2027-01-16T08:00:00+00:00"},
        },
    }


def test_an_account_without_measurements_is_still_an_answer() -> None:
    assert withings.build_measurement({}) == {"available": True, "measured_at": None, "metrics": {}}


# The stream is read by whatever is on the machine. Who was measured, and by which device,
# is nobody's to learn from it.
def test_nothing_identifying_is_published() -> None:
    ((_measured, state),) = withings.replay({}, [weigh_in(FIRST)])
    published = json.dumps(withings.build_measurement(state))
    for identifying in ("device-1", "hash-of-device-1", "Body+", "12"):
        assert identifying not in published.replace("2027-01-15", "")


# A restart reads the state back from the stream. Read back differently than written, the
# first sample after every restart would publish the same measurements again.
def test_the_payload_reads_back_as_the_state_it_was_built_from() -> None:
    state: withings.State = {"weight": (SECOND, 70.1), "systolic": (FIRST, 118.0)}
    assert withings.state_of(withings.build_measurement(state)) == state


@pytest.mark.parametrize(
    "payload", [None, "text", {"available": False, "reason": "login_required"}, {"available": True}]
)
def test_a_payload_that_is_no_reading_has_no_state(payload: Any) -> None:
    assert withings.state_of(payload) is None


# --- what the service publishes ---------------------------------------------------------


class Stream:
    """As much of Redis as the job uses: the ``withings`` stream, newest entry last."""

    def __init__(self, *measurements: dict[str, Any]) -> None:
        self.entries: list[dict[str, Any]] = list(measurements)
        self.fails = False

    def xrevrange(self, stream: str, count: int) -> list[tuple[bytes, dict[bytes, bytes]]]:
        assert stream == "withings"
        if self.fails:
            raise redis.exceptions.ConnectionError("down")
        newest_first = list(reversed(self.entries))[:count]
        return [(b"1-0", {b"measurement": json.dumps(entry).encode()}) for entry in newest_first]


@pytest.fixture
def stream(monkeypatch: pytest.MonkeyPatch) -> Stream:
    """A stream that ``publish`` appends to, as the real one is appended to."""
    r = Stream()

    def publish(target: Stream, name: str, measurement: dict[str, Any]) -> None:
        assert name == "withings"
        target.entries.append(measurement)

    monkeypatch.setattr(withings, "publish", publish)
    return r


def reading(**state: tuple[int, float]) -> dict[str, Any]:
    return withings.build_measurement(dict(state))


def tick(sync: withings.Sync, r: Any) -> None:
    sync.tick(r, "app", "app-secret")


# With nothing known, the answer is every measurement the account ever took. Published one
# by one, years of weigh-ins would enter the stream as if all had happened this minute.
def test_the_first_sample_publishes_where_the_account_stands_and_not_its_history(
    tokens: withings.Tokens, api: Api, stream: Stream
) -> None:
    api.measures(measured(weigh_in(FIRST, 70250), weigh_in(SECOND, 70100), group(FIRST, measure(SYSTOLIC, 118, 0))))

    tick(withings.Sync(tokens), stream)

    assert stream.entries == [reading(weight=(SECOND, 70.1), systolic=(FIRST, 118.0))]
    assert api.asked(withings.MEASURE_URL)[0]["lastupdate"] == 0


def test_a_sample_without_news_publishes_nothing(tokens: withings.Tokens, api: Api, stream: Stream) -> None:
    api.measures(measured(weigh_in(FIRST)), measured(), measured(weigh_in(FIRST)))
    sync = withings.Sync(tokens)

    for _ in range(3):
        tick(sync, stream)

    assert len(stream.entries) == 1


def test_a_new_measurement_is_an_entry_with_everything_known(tokens: withings.Tokens, api: Api, stream: Stream) -> None:
    api.measures(
        measured(weigh_in(FIRST, 70250), group(FIRST, measure(SYSTOLIC, 118, 0)), updatetime=SECOND),
        measured(weigh_in(THIRD, 70100), updatetime=THIRD + 60),
    )
    sync = withings.Sync(tokens)

    tick(sync, stream)
    tick(sync, stream)

    assert stream.entries[1] == reading(weight=(THIRD, 70.1), systolic=(FIRST, 118.0))
    # From a minute before the last answer: nothing stored in that very second is lost.
    assert api.asked(withings.MEASURE_URL)[1]["lastupdate"] == SECOND - withings.OVERLAP


# After a day without a network, two weigh-ins arrive in one answer.
def test_several_new_measurements_are_an_entry_each_oldest_first(
    tokens: withings.Tokens, api: Api, stream: Stream
) -> None:
    api.measures(measured(weigh_in(FIRST, 70250)), measured(weigh_in(THIRD, 70000), weigh_in(SECOND, 70100)))
    sync = withings.Sync(tokens)

    tick(sync, stream)
    tick(sync, stream)

    assert stream.entries[1:] == [reading(weight=(SECOND, 70.1)), reading(weight=(THIRD, 70.0))]


def test_a_late_measurement_older_than_the_one_known_publishes_nothing(
    tokens: withings.Tokens, api: Api, stream: Stream
) -> None:
    api.measures(measured(weigh_in(SECOND, 70100)), measured(weigh_in(FIRST, 70250)))
    sync = withings.Sync(tokens)

    tick(sync, stream)
    tick(sync, stream)

    assert stream.entries == [reading(weight=(SECOND, 70.1))]


# The service is restarted at every update. Starting from nothing each time, it would
# publish the unchanged state again, and ask for the whole history to find it.
def test_a_restart_goes_on_from_the_stream_s_last_reading(tokens: withings.Tokens, api: Api, stream: Stream) -> None:
    stream.entries.append(reading(weight=(SECOND, 70.1), systolic=(FIRST, 118.0)))
    api.measures(measured(), measured(weigh_in(THIRD, 70000)))
    sync = withings.Sync(tokens)

    tick(sync, stream)
    assert len(stream.entries) == 1
    assert api.asked(withings.MEASURE_URL)[0]["lastupdate"] == SECOND

    tick(sync, stream)
    assert stream.entries[1] == reading(weight=(THIRD, 70.0), systolic=(FIRST, 118.0))


# After a backfill into a stream the service had not written a reading to, the newest entry
# is the backfill's, and says what the service would say.
def test_a_backfilled_entry_is_not_said_again(tokens: withings.Tokens, api: Api, stream: Stream) -> None:
    stream.entries.append({**reading(weight=(SECOND, 70.1)), "backfilled": True})
    api.measures(measured())

    tick(withings.Sync(tokens), stream)

    assert len(stream.entries) == 1


# The newest entry is what a client shows. Left at "sign in", it would say so for as long
# as nobody steps on the scale.
def test_a_reading_follows_the_reason_there_was_none(tokens: withings.Tokens, api: Api, stream: Stream) -> None:
    stream.entries.extend([reading(weight=(SECOND, 70.1)), {"available": False, "reason": "login_required"}])
    api.measures(measured())

    tick(withings.Sync(tokens), stream)

    assert stream.entries[2] == reading(weight=(SECOND, 70.1))
    assert api.asked(withings.MEASURE_URL)[0]["lastupdate"] == SECOND


def test_without_an_application_the_stream_says_so_once(tokens: withings.Tokens, api: Api, stream: Stream) -> None:
    sync = withings.Sync(tokens)
    for _ in range(3):
        sync.tick(cast("redis.Redis", stream), None, "")

    assert stream.entries == [{"available": False, "reason": "not_configured"}]
    assert api.sent == []


# Each run still asks for measurements with the token it has, which is how a login that
# works again is noticed; the refresh token is the one not sent again.
def test_a_login_that_has_ended_is_published_once_and_logged_once(
    tokens: withings.Tokens, api: Api, stream: Stream, caplog: pytest.LogCaptureFixture
) -> None:
    api.measures(failure(401), failure(401), failure(401))
    api.oauth(failure(401))
    sync = withings.Sync(tokens)

    with caplog.at_level("INFO", logger="jobs.withings"):
        for _ in range(3):
            tick(sync, stream)

    assert stream.entries == [{"available": False, "reason": "login_required"}]
    assert [record.levelname for record in caplog.records] == ["WARNING"]
    assert len(api.asked(withings.OAUTH_URL)) == 1


# The journal is read by whoever looks after the machine, and kept.
def test_the_journal_holds_no_token(
    tokens: withings.Tokens, api: Api, stream: Stream, caplog: pytest.LogCaptureFixture
) -> None:
    api.measures(failure(401))
    api.oauth(failure(401))

    with caplog.at_level("DEBUG"):
        tick(withings.Sync(tokens), stream)

    for secret in ("access-1", "refresh-1", "app-secret"):
        assert secret not in caplog.text


@pytest.mark.parametrize("reply", [requests.ConnectionError("down"), failure(601)])
def test_a_failure_that_mends_itself_publishes_nothing(
    tokens: withings.Tokens, api: Api, stream: Stream, reply: Any
) -> None:
    api.measures(reply, measured(weigh_in(FIRST)))
    sync = withings.Sync(tokens)

    tick(sync, stream)
    assert stream.entries == []

    tick(sync, stream)
    assert stream.entries == [reading(weight=(FIRST, 70.25))]


# Not knowing what the stream holds, the job would take the account for new and publish
# its state on top of the same state.
def test_nothing_is_asked_or_written_until_the_stream_could_be_read(
    tokens: withings.Tokens, api: Api, stream: Stream
) -> None:
    stream.entries.append(reading(weight=(SECOND, 70.1)))
    stream.fails = True
    sync = withings.Sync(tokens)

    tick(sync, stream)
    assert api.sent == []

    stream.fails = False
    api.measures(measured())
    tick(sync, stream)
    assert len(stream.entries) == 1


def test_run_samples_with_the_credentials_it_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    sync = Mock()
    monkeypatch.setattr(withings, "_sync", sync)
    r = Mock()

    withings.run(r, client_id="app", client_secret="app-secret")

    sync.tick.assert_called_once_with(r, "app", "app-secret")


def test_the_tokens_are_kept_with_the_user_s_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", "/somewhere/state")
    assert withings.state_path() == pathlib.Path("/somewhere/state/yths.backend-service/withings.json")
