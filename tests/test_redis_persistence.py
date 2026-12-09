"""Exercise Redis AOF across Compose recreation with real Booking outbox state."""

import json
import subprocess

from services.shared.database import Database
from services.shared.redis_streams import BOOKING_STREAM, EVENT_FIELD, initialize_consumer_groups
from services.shared.stream_retry_store import StreamRetryStore
from test_booking_consumer import GROUP, BookingEventAudit, audit_rows, pending
from test_core_api import PROJECT, command
from test_outbox_relay import booking_event, create_booking, new_relay, published_at, stores
from test_stream_reliability import DLQ, consumer, recover


def redis_mount():
    container_id = command("ps", "-q", "redis")
    mounts = json.loads(subprocess.check_output(
        ["docker", "inspect", "--format", "{{json .Mounts}}", container_id], text=True,
    ))
    mount, = [item for item in mounts if item["Destination"] == "/data"]
    assert mount["Type"] == "volume"
    return container_id, mount["Name"]


def snapshot(client, database, event_id, entry_id):
    groups = client.xinfo_groups(BOOKING_STREAM) if client.exists(BOOKING_STREAM) else []
    return {
        "aof": client.config_get("appendonly", "appendfsync"),
        "stream": client.xrange(BOOKING_STREAM),
        "group": [(item["name"], item["last-delivered-id"], item["pending"]) for item in groups],
        "pel": [(item["message_id"], item["consumer"], item["times_delivered"])
                for item in client.xpending_range(BOOKING_STREAM, GROUP, entry_id, entry_id, 1)] if groups else [],
        "dlq": client.xrange(DLQ),
        "dlq_index": client.hgetall(f"{DLQ}:source-index"),
        "published_at": published_at(database, event_id),
    }


def test_redis_data_survives_compose_recreation(stores):
    database, client = stores
    initialize_consumer_groups(client, stream=BOOKING_STREAM)
    booking, _ = create_booking(43)
    event_id, envelope = booking_event(database, booking["id"], "booking.created")
    assert new_relay(stores).poll_once() == 1
    [(entry_id, fields)] = client.xrange(BOOKING_STREAM)
    assert json.loads(fields[EVENT_FIELD]) == envelope
    client.xreadgroup(GROUP, "qa-before-recreation", {BOOKING_STREAM: ">"}, count=1)
    assert pending(client, entry_id)

    audit_db = Database(database.engine.url, "booking", {"EventAudit": "event_audit", "StreamRetry": "stream_retry"})
    try:
        retry = StreamRetryStore(audit_db.session, audit_db.orm["StreamRetry"].__table__, BOOKING_STREAM, GROUP)
        audit = BookingEventAudit(audit_db.session, audit_db.orm["EventAudit"], GROUP)
        worker = consumer((audit_db, client, retry, audit), "qa-dlq")
        bad_id = client.xadd(BOOKING_STREAM, {EVENT_FIELD: "invalid JSON"})
        [(_, [(received_id, bad_fields)])] = client.xreadgroup(
            GROUP, "qa-dlq", {BOOKING_STREAM: ">"}, count=1,
        )
        assert received_id == bad_id and worker.process_entry(bad_id, bad_fields)

        before_container, before_volume = redis_mount()
        before = snapshot(client, database, event_id, entry_id)
        assert before["aof"] == {"appendonly": "yes", "appendfsync": "always"}
        assert before["published_at"] is not None
        assert before["group"] == [(GROUP, bad_id, 1)]
        assert len(before["dlq"]) == len(before["dlq_index"]) == 1
        print("Before down:", before_container, before_volume, json.dumps(before, default=str))
        client.connection_pool.disconnect()
        database.engine.dispose()
        audit_db.engine.dispose()

        command("down")
        command("up", "-d", "--wait", "--wait-timeout", "80")
        after_container, after_volume = redis_mount()
        after = snapshot(client, database, event_id, entry_id)
        print("After up:", after_container, after_volume, json.dumps(after, default=str))
        assert after_container != before_container
        assert after_volume == before_volume
        assert after_volume == f"{PROJECT}_redis-data"
        assert after == before

        resumed = consumer((audit_db, client, retry, audit), "qa-after-recreation")
        recover(resumed, client, entry_id)
        assert len(audit_rows(audit_db, event_id)) == 1
        assert published_at(database, event_id) == before["published_at"]
        assert new_relay(stores).poll_once() == 0
        assert client.xrange(BOOKING_STREAM) == before["stream"]
        assert client.xrange(DLQ) == before["dlq"]
        print("Resumed consumer committed one audit row and ACKed the original pending entry")
    finally:
        audit_db.engine.dispose()
