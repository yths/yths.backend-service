import json

from shared import publish


class _FakeRedis:
    def __init__(self):
        self.calls = []

    def xadd(self, stream, fields, maxlen=None, approximate=None):
        self.calls.append((stream, fields, maxlen, approximate))


def test_publish_writes_one_measurement_field_as_json():
    # The consumer decodes exactly one field, named `measurement`, holding a JSON object.
    # Any other shape reads back as None on the consuming side, which is indistinguishable
    # from the service being down.
    r = _FakeRedis()
    publish.publish(r, "vpn", {"connected": True, "city": "Reykjavík"})
    stream, fields, _maxlen, _approximate = r.calls[0]
    assert stream == "vpn"
    assert set(fields) == {"measurement"}
    assert json.loads(fields["measurement"]) == {"connected": True, "city": "Reykjavík"}


def test_publish_caps_the_stream_by_default():
    r = _FakeRedis()
    publish.publish(r, "vpn", {})
    assert r.calls[0][2] == publish.DEFAULT_MAXLEN


def test_publish_honours_a_jobs_own_cap():
    # claude_usage publishes ~2 KB per entry against ~50 bytes elsewhere, so it declares a
    # smaller cap. Ignoring it would be ~185 MB of redis for one stream.
    r = _FakeRedis()
    publish.publish(r, "claude_usage", {}, maxlen=2880)
    assert r.calls[0][2] == 2880


def test_publish_trims_approximately():
    # Exact trimming costs a scan on every write; approximate trimming is what makes the cap
    # free. The stream holds about maxlen entries, never fewer.
    r = _FakeRedis()
    publish.publish(r, "vpn", {})
    assert r.calls[0][3] is True


def test_connect_applies_bounded_timeouts():
    # A client with no timeout blocks forever on an unreachable server, and a job that blocks
    # forever holds its lock forever -- one wedged connection would silently stop that stream
    # for the rest of the session.
    client = publish.connect()
    assert client.connection_pool.connection_kwargs["socket_timeout"] == 5
    assert client.connection_pool.connection_kwargs["socket_connect_timeout"] == 2


def test_connect_overrides_reach_the_client():
    client = publish.connect(socket_timeout=0.5)
    assert client.connection_pool.connection_kwargs["socket_timeout"] == 0.5
