"""Booking audit worker checks against a fresh isolated Compose project."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from runpy import run_path
from threading import Barrier
from time import monotonic, sleep
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from redis.exceptions import ConnectionError
from sqlalchemy import URL, event, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from services.shared.database import Database
from services.shared.redis_streams import (
    BOOKING_STREAM, EVENT_FIELD, STREAM_GROUPS, RedisSettings, create_redis_client,
    deserialize_event, initialize_consumer_groups, publish_event,
)
from services.shared.stream_consumer import ConsumerSettings, StreamConsumer
from test_core_api import BOOKINGS, GATEWAY, PROJECT, ROOT, command, http
from test_outbox_relay import booking_event, create_booking, loopback_port, redis_entries, published_at


GROUP = STREAM_GROUPS[BOOKING_STREAM]
# Load the handler without importing the HTTP app in the host test runner.
BookingEventAudit = run_path(str(ROOT / "services/booking-service/app/event_audit.py"))["BookingEventAudit"]


def test_consumer_settings_and_blocking_read(monkeypatch):
    monkeypatch.setenv("STREAM_CONSUMER_BATCH_SIZE", "5")
    monkeypatch.setenv("STREAM_CONSUMER_BLOCK_MS", "25")
    settings = ConsumerSettings.from_env(2)
    client = Mock()
    client.xreadgroup.return_value = []
    consumer = StreamConsumer(client, stream=BOOKING_STREAM, handlers={}, settings=settings)
    other = StreamConsumer(client, stream=BOOKING_STREAM, handlers={}, settings=settings)
    assert consumer.consumer_name != other.consumer_name
    assert consumer.consume_once() == 0
    client.xreadgroup.assert_called_once_with(GROUP, consumer.consumer_name, {BOOKING_STREAM: ">"},
                                              count=5, block=25)


@pytest.mark.parametrize(("batch", "block"), [("0", "25"), ("101", "25"), ("1", "0"),
                                              ("1", "2000"), ("1", "not-an-int")])
def test_consumer_settings_reject_invalid_values(monkeypatch, batch, block):
    monkeypatch.setenv("STREAM_CONSUMER_BATCH_SIZE", batch)
    monkeypatch.setenv("STREAM_CONSUMER_BLOCK_MS", block)
    with pytest.raises(ValueError):
        ConsumerSettings.from_env(2)


def test_redis_connection_failure_waits_and_resumes(caplog):
    client = Mock()
    client.xreadgroup.side_effect = [ConnectionError("secret connection details"), []]
    consumer = StreamConsumer(client, stream=BOOKING_STREAM, handlers={}, settings=ConsumerSettings())
    stop = Mock()
    stop.is_set.side_effect = [False, False, False, False, True]
    consumer.run(stop)
    stop.wait.assert_called_once_with(1)
    assert client.xgroup_create.call_count == 2
    client.xack.assert_not_called()
    assert "stream_consumer_redis_unavailable" in caplog.text
    assert "secret connection details" not in caplog.text


@pytest.fixture(scope="module")
def stores():
    if not PROJECT.startswith("hotelgenie-phase2-consumer-"):
        pytest.skip("Use a fresh hotelgenie-phase2-consumer-* Compose project")
    assert GATEWAY == f"http://127.0.0.1:{loopback_port('gateway', 8080)}"
    postgres_port = loopback_port("postgres", 5432)
    redis_port = loopback_port("redis", 6379)
    password = command("exec", "-T", "booking-service", "python", "-c",
                       "import os; print(os.environ['DB_PASSWORD'])")
    database = Database(
        URL.create("postgresql+psycopg", username="hg_booking", password=password, host="127.0.0.1",
                   port=postgres_port, database="hotelgenie"),
        "booking", {"EventAudit": "event_audit", "Outbox": "outbox"},
    )
    try:
        with create_redis_client(RedisSettings(f"redis://127.0.0.1:{redis_port}/0")) as client:
            with database.session() as session:
                assert session.scalar(text("SELECT current_user")) == "hg_booking"
                assert session.scalar(select(func.count()).select_from(database.orm["EventAudit"])) == 0
            assert client.dbsize() == 0
            yield database, client
    finally:
        database.engine.dispose()


def make_consumer(stores, name, *, client=None, factory=None):
    database, redis = stores
    audit = BookingEventAudit(
        factory if factory is not None else database.session, database.orm["EventAudit"], GROUP,
    )
    return StreamConsumer(
        redis if client is None else client, stream=BOOKING_STREAM,
        handlers={"booking.created": audit, "booking.cancelled": audit},
        settings=ConsumerSettings(batch_size=1, block_ms=100), consumer_name=name,
    )


def envelope():
    path = ROOT / "docs/contracts/examples/booking-created.event.json"
    return dict(json.loads(path.read_text(encoding="utf-8")), event_id=str(uuid4()), correlation_id=str(uuid4()))


def audit_rows(database, event_id):
    model = database.orm["EventAudit"]
    with database.session() as session:
        return session.scalars(select(model).where(model.event_id == UUID(str(event_id)))).all()


def pending(client, entry_id):
    return bool(client.xpending_range(BOOKING_STREAM, GROUP, entry_id, entry_id, 1))


def logs(service):
    output = command("logs", "--no-color", "--no-log-prefix", service)
    return [json.loads(line) for line in output.splitlines() if line.startswith("{")]


def wait_for(predicate):
    deadline = monotonic() + 15
    while monotonic() < deadline:
        result = predicate()
        if result:
            return result
        sleep(0.15)
    pytest.fail("Timed out waiting for worker evidence")


@contextmanager
def workers(*names):
    command("up", "-d", "--no-deps", *names)
    try:
        yield
    finally:
        command("stop", *names)


def test_worker_consumes_api_create_and_cancel(stores):
    database, client = stores
    booking, token = create_booking(40)
    created = booking_event(database, booking["id"], "booking.created")
    http("PATCH", f"{BOOKINGS}/{booking['id']}", body={"status": "cancelled"}, token=token)
    cancelled = booking_event(database, booking["id"], "booking.cancelled")
    with workers("booking-relay", "booking-consumer"):
        for event_id, expected in (created, cancelled):
            def acknowledged():
                return next((row for row in logs("booking-consumer")
                             if row.get("event_id") == str(event_id)
                             and row["message"] == "stream_event_acknowledged"), None)

            log = wait_for(acknowledged)
            assert log["outcome"] == "processed"
            [(entry_id, published)] = redis_entries(client, event_id)
            assert entry_id == log["redis_entry_id"]
            assert published == expected
            assert published_at(database, event_id) is not None
            [audit] = audit_rows(database, event_id)
            assert (audit.consumer_group, audit.event_type, audit.correlation_id) == (
                GROUP, expected["event_type"], expected["correlation_id"],
            )
            assert audit.processed_at is not None
            assert not pending(client, entry_id)
    assert any(row["message"] == "booking_consumer_stopped" for row in logs("booking-consumer"))
    print("A/B: API create/cancel -> outbox -> valid Redis events -> 2 audit rows -> ACK; graceful stop")


def test_duplicate_deliveries_are_both_acked(stores):
    database, client = stores
    item = envelope()
    consumer = make_consumer(stores, "qa-duplicate")
    ids = [publish_event(client, item), publish_event(client, item)]
    assert ids[0] != ids[1]
    assert [consumer.consume_once(), consumer.consume_once()] == [1, 1]
    assert len(audit_rows(database, item["event_id"])) == 1
    assert all(not pending(client, entry_id) for entry_id in ids)
    print("C: 2 entries, 1 PostgreSQL audit, both ACK")


def test_concurrent_consumers_claim_uuid_atomically(stores):
    database, client = stores
    item = envelope()
    ids = [publish_event(client, item), publish_event(client, item)]
    both_started = Barrier(2)

    class ConcurrentSession(Session):
        pass

    @event.listens_for(ConcurrentSession, "after_begin")
    def transaction_started(session, transaction, connection):
        both_started.wait(timeout=8)

    factory = sessionmaker(database.engine, class_=ConcurrentSession)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(make_consumer(stores, name, factory=factory).consume_once)
                   for name in ("qa-concurrent-1", "qa-concurrent-2")]
        assert [future.result(timeout=12) for future in futures] == [1, 1]
    assert len(audit_rows(database, item["event_id"])) == 1
    assert all(not pending(client, entry_id) for entry_id in ids)
    print("D: 2 consumers overlap in DB transactions, 1 audit, both ACK")


def test_database_commit_failure_leaves_entry_pending(stores, caplog):
    database, client = stores
    item = envelope()
    entry_id = publish_event(client, item)

    class FailingSession(Session):
        pass

    @event.listens_for(FailingSession, "before_commit")
    def abort_commit(session):
        session.execute(text("SELECT 1 / 0"))

    factory = sessionmaker(database.engine, class_=FailingSession)
    consumer = make_consumer(stores, "qa-db-failure", factory=factory)
    assert consumer.consume_once() == 0
    assert audit_rows(database, item["event_id"]) == []
    assert pending(client, entry_id)
    assert any(row.message == "stream_handler_failed" for row in caplog.records)
    print("E: audit rolled back, entry still in PEL")


def test_ack_failure_and_controlled_pending_replay(stores, caplog):
    database, client = stores
    item = envelope()
    entry_id = publish_event(client, item)

    def fail_ack(*args):
        assert len(audit_rows(database, item["event_id"])) == 1
        raise ConnectionError("synthetic-sensitive-details")

    broken_ack = Mock(wraps=client)
    broken_ack.xack.side_effect = fail_ack
    assert make_consumer(stores, "qa-ack-failure", client=broken_ack).consume_once() == 0
    assert len(audit_rows(database, item["event_id"])) == 1
    assert pending(client, entry_id)
    assert any(row.message == "stream_ack_failed" for row in caplog.records)
    assert "synthetic-sensitive-details" not in caplog.text

    recovered = make_consumer(stores, "qa-manual-replay")
    [(claimed_id, fields)] = client.xclaim(BOOKING_STREAM, GROUP, recovered.consumer_name, 0, [entry_id])
    assert claimed_id == entry_id
    assert recovered.process_entry(claimed_id, fields)
    assert not pending(client, entry_id)
    assert len(audit_rows(database, item["event_id"])) == 1
    print("F: audit visible from another transaction before XACK, controlled XCLAIM -> duplicate -> ACK")


def test_worker_restart_preserves_deduplication(stores):
    database, client = stores
    item = envelope()

    def wait_for_ack(entry_id):
        return wait_for(lambda: next((row for row in logs("booking-consumer")
                                     if row.get("redis_entry_id") == entry_id
                                     and row["message"] == "stream_event_acknowledged"), None))

    with workers("booking-consumer"):
        first_id = publish_event(client, item)
        first = wait_for_ack(first_id)
        assert first["outcome"] == "processed"
    [before] = audit_rows(database, item["event_id"])
    with workers("booking-consumer"):
        second_id = publish_event(client, item)
        second = wait_for_ack(second_id)
        assert second["outcome"] == "duplicate"
    [after] = audit_rows(database, item["event_id"])
    assert first["consumer_name"] != second["consumer_name"]
    assert before.processed_at == after.processed_at
    assert all(not pending(client, entry_id) for entry_id in (first_id, second_id))
    print("G: restarted worker has new identity, persisted audit timestamp unchanged, replay ACKed")


def test_invalid_schema_and_unsupported_events_are_not_acked(stores, caplog):
    database, client = stores
    malformed = "{synthetic-sensitive-content"
    bad_payload = dict(envelope(), payload={})
    unknown_type = dict(envelope(), event_type="booking.unknown")
    future_version = dict(envelope(), event_version=2)
    other_stream = json.loads((ROOT / "docs/contracts/examples/review-submitted.event.json").read_text(
        encoding="utf-8",
    ))
    assert deserialize_event(json.dumps(other_stream)) == other_stream
    entries = [malformed, b"\xff", *(json.dumps(item) for item in
                                      (bad_payload, unknown_type, future_version, other_stream))]
    ids = [client.xadd(BOOKING_STREAM, {EVENT_FIELD: raw}) for raw in entries]
    initialize_consumer_groups(client, stream=BOOKING_STREAM)
    redis_port = loopback_port("redis", 6379)
    with create_redis_client(RedisSettings(f"redis://127.0.0.1:{redis_port}/0"), decode_responses=False) as raw:
        consumer = make_consumer(stores, "qa-rejected", client=raw)
        assert [consumer.consume_once() for _ in ids] == [0] * len(ids)
    reasons = {row.redis_entry_id: row.reason for row in caplog.records if row.message == "stream_event_rejected"}
    assert [reasons[entry_id] for entry_id in ids] == [
        "invalid_envelope", "invalid_envelope", "invalid_envelope", "unsupported_event_type",
        "unsupported_event_version", "unsupported_event_type",
    ]
    assert all(pending(client, entry_id) for entry_id in ids)
    assert all(audit_rows(database, item["event_id"]) == []
               for item in (bad_payload, unknown_type, future_version, other_stream))
    assert "synthetic-sensitive-content" not in caplog.text
    print("H: 6 invalid/unsupported entries in PEL, 0 audit, sanitized reasons logged")
