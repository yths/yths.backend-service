import json
from typing import Any

import pytest

import stream_rebuild
from stream_rebuild import Entry


def entry(entry_id: bytes, **measurement: Any) -> Entry:
    return entry_id, {b"measurement": json.dumps(measurement).encode()}


def reading(entry_id: bytes, value: float = 5.0) -> Entry:
    """An entry the service wrote with a measurement in it."""
    return entry(entry_id, available=True, value=value)


def refusal(entry_id: bytes) -> Entry:
    """An entry the service wrote to say why it had no measurement."""
    return entry(entry_id, available=False, reason="login_required")


def backfilled(entry_id: bytes, value: float = 1.0) -> Entry:
    return entry(entry_id, available=True, value=value, backfilled=True)


def past(*moments: int, value: float = 1.0) -> dict[int, dict[str, Any]]:
    return {moment: {"available": True, "value": value, "backfilled": True} for moment in moments}


def ids(entries: list[Entry]) -> list[bytes]:
    return [entry_id for entry_id, _fields in entries]


# The whole point: older entries first, and what the service wrote exactly as it wrote it.
def test_the_past_goes_before_what_the_service_wrote_and_that_is_untouched() -> None:
    recorded = [reading(b"1000-0"), reading(b"2000-3")]

    entries = stream_rebuild.rebuilt(recorded, past(200, 100))

    assert ids(entries) == [b"100-0", b"200-0", b"1000-0", b"2000-3"]
    assert entries[2:] == recorded


# From its first reading on, the stream holds what was answered at the time. A later
# account of the same hours, laid between those entries, would be a second, different record.
def test_a_moment_the_service_already_recorded_is_not_put_in() -> None:
    recorded = [reading(b"1000-0"), reading(b"3000-0")]
    assert stream_rebuild.rebuilt(recorded, past(1000, 2000, 4000)) == recorded


# A service that ran for a week before anybody signed it in has a week of "sign in" at the
# front of its stream. Taken for the start of its record, that week would stay without a past.
def test_the_past_reaches_up_to_the_first_reading_around_the_reasons_there_was_none() -> None:
    recorded = [refusal(b"1000-0"), refusal(b"2000-0"), reading(b"3000-0")]

    entries = stream_rebuild.rebuilt(recorded, past(500, 1500, 2500, 3500))

    assert ids(entries) == [b"500-0", b"1000-0", b"1500-0", b"2000-0", b"2500-0", b"3000-0"]
    assert [found for found in entries if not stream_rebuild.is_backfilled(found[1])] == recorded


def test_a_stream_that_never_had_a_reading_takes_the_whole_past() -> None:
    assert ids(stream_rebuild.rebuilt([refusal(b"1000-0")], past(500, 1500))) == [b"500-0", b"1000-0", b"1500-0"]


# Redis refuses an id it already holds, and one refused command fails the transaction with
# the stream already deleted in it.
def test_a_moment_whose_id_the_service_used_is_not_put_in() -> None:
    recorded = [refusal(b"1000-0"), reading(b"3000-0")]
    assert stream_rebuild.rebuilt(recorded, past(1000)) == recorded


# Run a second time, the first run's entries were kept as if the service had written them,
# and the stream got every past moment twice.
def test_running_it_again_replaces_what_it_put_in_before() -> None:
    existing = [backfilled(b"100-0", value=1.0), backfilled(b"150-0"), reading(b"1000-0")]

    entries = stream_rebuild.rebuilt(existing, past(100, value=2.0))

    assert ids(entries) == [b"100-0", b"1000-0"]
    assert json.loads(entries[0][1][b"measurement"])["value"] == 2.0
    assert entries[1] == existing[2]


def test_removing_leaves_only_what_the_service_wrote() -> None:
    existing = [backfilled(b"100-0"), reading(b"1000-0")]
    assert stream_rebuild.rebuilt(existing, {}) == existing[1:]


def test_a_stream_with_nothing_in_it_takes_the_whole_past() -> None:
    assert ids(stream_rebuild.rebuilt([], past(200, 100))) == [b"100-0", b"200-0"]


# An entry that is not a measurement is the service's as far as this module can tell, and
# must come back out of the rebuild as it went in.
@pytest.mark.parametrize("fields", [{}, {b"measurement": b"{not json"}, {b"measurement": b"[1, 2]"}])
def test_an_entry_that_cannot_be_read_is_kept_as_the_service_s(fields: dict[bytes, bytes]) -> None:
    assert not stream_rebuild.is_backfilled(fields)
    assert stream_rebuild.rebuilt([(b"5-0", fields)], {}) == [(b"5-0", fields)]


class Pipe:
    """A watching pipeline: reads answer at once, writes are collected after ``multi``."""

    def __init__(self, existing: list[Entry]) -> None:
        self.existing = existing
        self.commands: list[tuple[Any, ...]] = []

    def xrange(self, stream: str) -> list[Entry]:
        return self.existing

    def multi(self) -> None:
        self.commands.append(("multi",))

    def delete(self, stream: str) -> None:
        self.commands.append(("delete", stream))

    def xadd(self, stream: str, fields: dict[bytes, bytes], id: bytes) -> None:
        self.commands.append(("xadd", stream, id, fields))


class Redis:
    """``transaction`` as redis-py runs it: the function is called with a pipeline that watches."""

    def __init__(self, existing: list[Entry]) -> None:
        self.pipe = Pipe(existing)
        self.watched: tuple[str, ...] = ()

    def transaction(self, function: Any, *watches: str) -> None:
        self.watched = watches
        function(self.pipe)


# Deleted and written in two steps, the stream is empty for a moment, and an entry the
# service writes in between is either lost or older than the entries written after it.
def test_the_stream_is_deleted_and_written_again_in_one_watched_transaction() -> None:
    recorded = [reading(b"1000-0")]
    r: Any = Redis(recorded)

    assert stream_rebuild.rebuild(r, "weather", past(100)) == (1, 1, 0)

    assert r.watched == ("weather",)
    assert [command[0] for command in r.pipe.commands] == ["multi", "delete", "xadd", "xadd"]
    assert r.pipe.commands[1] == ("delete", "weather")
    assert r.pipe.commands[2][:3] == ("xadd", "weather", b"100-0")
    assert r.pipe.commands[3][2:] == recorded[0]


def test_a_dry_run_counts_and_writes_nothing() -> None:
    r: Any = Redis([backfilled(b"100-0"), reading(b"1000-0")])

    assert stream_rebuild.rebuild(r, "weather", past(100, 200), dry_run=True) == (1, 2, 1)
    assert r.pipe.commands == []


# Read after a dry run, "taken out" and "put in" would be a stream somebody believes changed.
def test_a_dry_run_is_reported_as_what_would_happen() -> None:
    assert "would be" in stream_rebuild.report((1, 2, 1), dry_run=True)
    assert "would be" not in stream_rebuild.report((1, 2, 1), dry_run=False)
