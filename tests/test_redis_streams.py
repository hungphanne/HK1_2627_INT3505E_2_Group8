"""Redis Foundation checks. Set HOTELGENIE_TEST_REDIS_URL only for a fresh Redis."""
import json
import os
from pathlib import Path
import re
import socket
from unittest.mock import Mock, call

import pytest
from redis.exceptions import ResponseError, TimeoutError

from services.shared import redis_streams as streams


EXAMPLES = Path(__file__).resolve().parents[1] / "docs" / "contracts" / "examples"
EVENT_FILES = sorted(EXAMPLES.glob("*.event.json"))


def example(name):
    return json.loads((EXAMPLES / f"{name}.event.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def clean_redis_env(monkeypatch):
    for name in ("REDIS_URL", "REDIS_CONNECT_TIMEOUT_SECONDS", "REDIS_SOCKET_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)


def test_settings_defaults_and_overrides(monkeypatch):
    redis_url = "redis://test:synthetic-password@localhost:6380/4"
    monkeypatch.setenv("REDIS_URL", redis_url)
    defaults = streams.RedisSettings.from_env()
    assert (defaults.connect_timeout, defaults.socket_timeout) == (2, 5)
    assert redis_url not in repr(defaults)
    monkeypatch.setenv("REDIS_CONNECT_TIMEOUT_SECONDS", "0.25")
    monkeypatch.setenv("REDIS_SOCKET_TIMEOUT_SECONDS", "3.5")
    with streams.create_redis_client() as client:
        options = client.connection_pool.connection_kwargs
        assert (options["socket_connect_timeout"], options["socket_timeout"]) == (0.25, 3.5)
        assert options["decode_responses"] is True
        assert options["db"] == 4


@pytest.mark.parametrize("url", ["", "http://localhost", "redis://", "redis://localhost:xyz",
                                  "redis://localhost/0?socket_timeout=0"])
def test_invalid_url(monkeypatch, url):
    monkeypatch.setenv("REDIS_URL", url)
    with pytest.raises(streams.RedisConfigurationError, match="REDIS_URL"):
        streams.RedisSettings.from_env()


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "invalid"])
def test_invalid_timeout(monkeypatch, value):
    monkeypatch.setenv("REDIS_URL", "redis://localhost/0")
    monkeypatch.setenv("REDIS_SOCKET_TIMEOUT_SECONDS", value)
    with pytest.raises(streams.RedisConfigurationError, match="REDIS_SOCKET_TIMEOUT_SECONDS"):
        streams.RedisSettings.from_env()


@pytest.mark.parametrize("path", EVENT_FILES, ids=lambda path: path.stem)
def test_event_roundtrip(path):
    event = json.loads(path.read_text(encoding="utf-8"))
    encoded = streams.serialize_event(event)
    assert streams.deserialize_event(encoded) == event
    assert streams.deserialize_event(encoded.encode("utf-8")) == event


@pytest.mark.parametrize(("field", "value"), [
    ("event_id", "1-2"), ("event_version", 2), ("event_version", True),
    ("event_type", []), ("event_type", "unknown"), ("occurred_at", "not-a-timestamp"),
    ("producer", "review-service"), ("payload", {}), ("secret", "sensitive"),
])
def test_invalid_event(field, value):
    event = example("booking-created")
    event[field] = value
    client = Mock()
    with pytest.raises(streams.InvalidEventError, match="Event|event_type"):
        streams.publish_event(client, event)
    client.xadd.assert_not_called()
    with pytest.raises(streams.InvalidEventError) as error:
        streams.deserialize_event(json.dumps(event))
    assert "sensitive" not in str(error.value)


@pytest.mark.parametrize("raw", ["{", "[]", b"\xFF", None])
def test_invalid_json(raw):
    with pytest.raises(streams.InvalidEventError):
        streams.deserialize_event(raw)


def test_initialize_consumer_groups():
    client = Mock()
    streams.initialize_consumer_groups(client)
    assert client.xgroup_create.call_args_list == [
        call("hotelgenie:events:booking", "booking-audit-v1", id="0-0", mkstream=True),
        call("hotelgenie:events:review-submitted", "ai-moderation-v1", id="0-0", mkstream=True),
        call("hotelgenie:events:review-moderated", "review-moderation-v1", id="0-0", mkstream=True),
    ]
    assert streams.dlq_stream("ai-moderation-v1") == "hotelgenie:events:dlq:ai-moderation-v1"


def test_initialization_only_suppresses_busygroup():
    client = Mock()
    client.xgroup_create.side_effect = ResponseError("BUSYGROUP Consumer Group name already exists")
    streams.initialize_consumer_groups(client, stream=streams.REVIEW_MODERATED_STREAM)
    client.xgroup_create.assert_called_once_with(
        streams.REVIEW_MODERATED_STREAM, "review-moderation-v1", id="0-0", mkstream=True,
    )
    client.xgroup_create.side_effect = ResponseError("WRONGTYPE")
    with pytest.raises(ResponseError, match="WRONGTYPE"):
        streams.initialize_consumer_groups(client)


def test_connection_failure(caplog):
    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0))
        settings = streams.RedisSettings(f"redis://127.0.0.1:{endpoint.getsockname()[1]}/0",
                                         connect_timeout=0.2, socket_timeout=0.2)
        with streams.create_redis_client(settings) as client:
            with pytest.raises(streams.RedisUnavailableError, match="xgroup_create"):
                streams.initialize_consumer_groups(client)
    assert caplog.records[-1].redis_operation == "xgroup_create"


def test_publish_timeout_is_sanitized(caplog):
    client = Mock()
    client.xadd.side_effect = TimeoutError("synthetic-password")
    with pytest.raises(streams.RedisUnavailableError, match="xadd") as error:
        streams.publish_event(client, example("review-submitted"))
    assert caplog.records[-1].redis_stream == streams.REVIEW_SUBMITTED_STREAM
    assert "synthetic-password" not in caplog.text
    assert "synthetic-password" not in str(error.value)
    client.xadd.assert_called_once()


def test_isolated_redis_groups_and_roundtrip():
    url = os.getenv("HOTELGENIE_TEST_REDIS_URL")
    if not url:
        pytest.skip("Set HOTELGENIE_TEST_REDIS_URL to a fresh, isolated Redis instance")
    with streams.create_redis_client(streams.RedisSettings(url)) as client:
        assert client.dbsize() == 0, "The Redis integration test requires an empty isolated DB"
        for stream, group in streams.STREAM_GROUPS.items():
            events = [json.loads(path.read_text(encoding="utf-8")) for path in EVENT_FILES]
            event = next(event for event in events if streams.EVENT_STREAMS[event["event_type"]] == stream)
            entry_id = streams.publish_event(client, event)
            assert re.fullmatch(r"\d+-\d+", entry_id)
            assert entry_id != event["event_id"]
            streams.initialize_consumer_groups(client, stream=stream)
            [(read_stream, [(read_id, fields)])] = client.xreadgroup(group, "wp1-test", {stream: ">"})
            assert (read_stream, read_id) == (stream, entry_id)
            assert set(fields) == {"event"}
            assert streams.deserialize_event(fields["event"]) == event
            assert client.xack(stream, group, entry_id) == 1
            streams.initialize_consumer_groups(client)
            assert client.xinfo_groups(stream)[0]["last-delivered-id"] == entry_id
            assert client.xreadgroup(group, "wp1-test", {stream: ">"}) == []
