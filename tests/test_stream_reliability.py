"""Retries, reclaim, DLQ and broker/database recovery against a disposable stack."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
import json
from threading import Barrier, Event
from time import sleep
from unittest.mock import Mock

import pytest
from redis.exceptions import ConnectionError, RedisError
from sqlalchemy import URL, func, select, text
from sqlalchemy.exc import SQLAlchemyError

from services.shared.database import Database
from services.shared.redis_streams import (
    BOOKING_STREAM, EVENT_FIELD, RedisSettings, create_redis_client, dlq_stream,
    initialize_consumer_groups, publish_event,
)
from services.shared.stream_consumer import ConsumerSettings
from services.shared.stream_reliability import (
    DLQ_SCRIPT, PermanentEventError, ReliabilitySettings, ReliableStreamConsumer, TransientEventError,
)
from services.shared.stream_retry_store import StreamRetryStore
from test_booking_consumer import GROUP, BookingEventAudit, audit_rows, envelope, logs, pending, wait_for, workers
from test_core_api import GATEWAY, PROJECT, command
from test_outbox_relay import loopback_port


DLQ = dlq_stream(GROUP)
FAST = ReliabilitySettings(max_attempts=3, reclaim_idle_ms=150, retry_delays=(0.4, 0.6),
                           reclaim_batch_size=10, scan_interval=0.05, handler_timeout_ms=80)


def test_default_policy_and_timeout_budget(monkeypatch):
    for key in ("STREAM_MAX_ATTEMPTS", "STREAM_RETRY_DELAYS_SECONDS", "STREAM_RECLAIM_IDLE_MS",
                "STREAM_RECLAIM_BATCH_SIZE", "STREAM_RECLAIM_INTERVAL_SECONDS", "STREAM_HANDLER_TIMEOUT_MS"):
        monkeypatch.delenv(key, raising=False)
    settings = ReliabilitySettings.from_env(RedisSettings("redis://localhost/0"))
    assert (settings.max_attempts, settings.reclaim_idle_ms, settings.retry_delays) == (5, 30000, (30, 60, 120, 240))
    monkeypatch.setenv("STREAM_RECLAIM_IDLE_MS", "12000")
    with pytest.raises(ValueError, match="timeout budgets"):
        ReliabilitySettings.from_env(RedisSettings("redis://localhost/0"))


@pytest.mark.parametrize("policy", [
    {"retry_delays": (1,)}, {"reclaim_batch_size": 0}, {"retry_delays": (1, float("inf"), 2, 3)},
    {"scan_interval": 0}, {"handler_timeout_ms": 30000},
])
def test_reject_invalid_policy(policy):
    with pytest.raises(ValueError):
        ReliabilitySettings(**policy)


def test_recovery_scan_is_throttled_while_idle_reads_block():
    client = Mock()
    client.xautoclaim.return_value = ("0-0", [], [])
    client.xreadgroup.return_value = []
    store = Mock()
    store.due.return_value = []
    worker = ReliableStreamConsumer(
        client, stream=BOOKING_STREAM, handlers={}, settings=ConsumerSettings(block_ms=75),
        store=store, policy=replace(FAST, scan_interval=60), processed_check=Mock(),
    )
    assert [worker.consume_once(), worker.consume_once()] == [0, 0]
    client.xautoclaim.assert_called_once()
    assert [call.kwargs["block"] for call in client.xreadgroup.call_args_list] == [75, 75]


@pytest.fixture(scope="module")
def stores():
    if not PROJECT.startswith("hotelgenie-phase2-reliability-"):
        pytest.skip("Use a fresh isolated hotelgenie-phase2-reliability-* project")
    assert GATEWAY == f"http://127.0.0.1:{loopback_port('gateway', 8080)}"
    password = command("exec", "-T", "booking-service", "python", "-c",
                       "import os; print(os.environ['DB_PASSWORD'])")
    database = Database(
        URL.create("postgresql+psycopg", username="hg_booking", password=password, host="127.0.0.1",
                   port=loopback_port("postgres", 5432), database="hotelgenie"),
        "booking", {"EventAudit": "event_audit", "StreamRetry": "stream_retry"},
    )
    try:
        settings = RedisSettings(f"redis://127.0.0.1:{loopback_port('redis', 6379)}/0", 0.5, 0.5)
        with create_redis_client(settings) as redis:
            assert redis.dbsize() == 0
            assert redis.config_get("appendonly") == {"appendonly": "yes"}
            assert redis.config_get("appendfsync") == {"appendfsync": "always"}
            with database.session() as session:
                assert session.scalar(select(func.count()).select_from(database.orm["StreamRetry"])) == 0
            initialize_consumer_groups(redis, stream=BOOKING_STREAM)
            store = StreamRetryStore(database.session, database.orm["StreamRetry"].__table__, BOOKING_STREAM, GROUP)
            audit = BookingEventAudit(database.session, database.orm["EventAudit"], GROUP)
            yield database, redis, store, audit
    finally:
        database.engine.dispose()


def consumer(stores, name, *, handler=None, client=None, policy=FAST):
    _, redis, store, audit = stores
    return ReliableStreamConsumer(
        redis if client is None else client, stream=BOOKING_STREAM,
        handlers={"booking.created": audit if handler is None else handler},
        settings=ConsumerSettings(batch_size=1, block_ms=15), consumer_name=name,
        store=store, policy=policy, processed_check=audit.was_processed,
    )


def failed(*args):
    raise TransientEventError("synthetic-sensitive-error")


def abandoned(client, item):
    entry_id = publish_event(client, item)
    [(_, [(received, _)])] = client.xreadgroup(GROUP, "qa-exited-consumer", {BOOKING_STREAM: ">"}, count=1)
    assert received == entry_id
    return entry_id


def dlqs(client, entry_id):
    records = [json.loads(fields["metadata"]) for _, fields in client.xrange(DLQ)]
    return [record for record in records if record["source_entry_id"] == entry_id]


def recover(worker, redis, entry_id):
    def recovered():
        worker.recover_once()
        return not pending(redis, entry_id)

    wait_for(recovered)


def test_transient_retry_backoff_and_restart(stores, caplog):
    database, redis, store, audit = stores
    item = envelope()
    entry_id = publish_event(redis, item)
    first = consumer(stores, "before-restart", handler=failed)
    assert first.consume_once() == 0
    assert pending(redis, entry_id)
    row = store.load(entry_id)
    assert row["state"] == "retry" and row["attempt_count"] == 1
    assert row["next_retry_at"] - row["last_failed_at"] == timedelta(seconds=0.4)
    assert row["first_failed_at"] == row["last_failed_at"]

    callback = Mock(wraps=audit)
    restarted = consumer(stores, "after-restart", handler=callback)
    assert restarted.process_entry(entry_id) is False
    assert restarted.consume_once() == 0
    callback.assert_not_called()
    recover(restarted, redis, entry_id)
    assert callback.call_count == 1
    settled = store.load(entry_id)
    assert settled["state"] == "ack" and settled["attempt_count"] == 2
    assert settled["first_failed_at"] == row["first_failed_at"]
    assert len(audit_rows(database, item["event_id"])) == 1
    assert "synthetic-sensitive-error" not in caplog.text
    print("A/B/D: first failure persisted; no early handler call; restarted poller ACKed attempt 2")


def test_reclaim_abandoned_delivery_with_compose_worker(stores):
    database, redis, store, _ = stores
    item = envelope()
    entry_id = abandoned(redis, item)
    assert pending(redis, entry_id) and store.load(entry_id) is None
    with workers("booking-consumer"):
        wait_for(lambda: not pending(redis, entry_id))
    assert len(audit_rows(database, item["event_id"])) == 1
    assert store.load(entry_id)["attempt_count"] == 1
    assert any(row.get("redis_entry_id") == entry_id and row.get("outcome") == "processed"
               for row in logs("booking-consumer"))
    print("C: Compose worker reclaimed an abandoned PEL entry and committed one audit")


def test_exhaustion_and_retry_delays(stores):
    database, redis, store, _ = stores
    item = envelope()
    entry_id = publish_event(redis, item)
    handler = Mock(side_effect=failed)
    worker = consumer(stores, "qa-exhaustion", handler=handler)
    assert worker.consume_once() == 0
    initial = store.load(entry_id)

    def second_failure():
        worker.recover_once()
        row = store.load(entry_id)
        return row if row["attempt_count"] == 2 else None

    retry = wait_for(second_failure)
    assert retry["next_retry_at"] - retry["last_failed_at"] == timedelta(seconds=0.6)
    assert retry["first_failed_at"] == initial["first_failed_at"]
    recover(worker, redis, entry_id)
    assert handler.call_count == 3 and not audit_rows(database, item["event_id"])
    [metadata] = dlqs(redis, entry_id)
    assert metadata == {
        "source_stream": BOOKING_STREAM, "consumer_group": GROUP, "source_entry_id": entry_id,
        "event_id": item["event_id"], "correlation_id": item["correlation_id"],
        "event_type": "booking.created", "event_version": 1, "attempt_count": 3,
        "reason_code": "transient_handler_error", "failed_at": store.load(entry_id)["last_failed_at"].isoformat(),
    }
    print("E: attempts 1–3, scheduled delays 0.4/0.6 s, one DLQ record, source ACK")


@pytest.mark.parametrize(("changes", "reason"), [
    ({"event_version": 2}, "unsupported_event_version"),
    ({"event_type": "synthetic-private-type"}, "unsupported_event_type"),
    ({"payload": {"content": "synthetic-private-payload"}}, "invalid_envelope"),
])
def test_invalid_or_unsupported_goes_to_dlq(stores, changes, reason):
    database, redis, store, _ = stores
    item = {**envelope(), "correlation_id": "synthetic-private-correlation", **changes}
    entry_id = redis.xadd(BOOKING_STREAM, {EVENT_FIELD: json.dumps(item)})
    assert consumer(stores, "qa-invalid").consume_once() == 1
    [metadata] = dlqs(redis, entry_id)
    assert metadata["reason_code"] == reason and metadata["attempt_count"] == 1
    assert "synthetic-private" not in json.dumps(metadata)
    assert not audit_rows(database, item["event_id"])
    assert not pending(redis, entry_id) and store.load(entry_id)["state"] == "dead"


def test_dlq_write_failure_holds_source_until_redis_write_recovers(stores):
    _, redis, store, _ = stores
    entry_id = publish_event(redis, envelope())
    worker = consumer(stores, "qa-dlq-write-error", policy=replace(FAST, max_attempts=1), handler=failed)
    bad_index = f"{DLQ}:qa-wrongtype"
    redis.set(bad_index, "test-only")
    worker._write_dlq = lambda keys, args: redis.eval(DLQ_SCRIPT, 2, keys[0], bad_index, *args)
    assert worker.consume_once() == 0
    assert pending(redis, entry_id) and dlqs(redis, entry_id) == []
    assert store.load(entry_id)["state"] == "dead"
    recover(consumer(stores, "qa-dlq-recovered"), redis, entry_id)
    assert len(dlqs(redis, entry_id)) == 1
    print("G: Lua WRONGTYPE left source pending; recovery wrote one DLQ record before ACK")


def test_dlq_ack_failure_and_recovery_are_idempotent(stores):
    _, redis, store, _ = stores

    def permanent(item):
        raise PermanentEventError("synthetic-secret")

    entry_id = publish_event(redis, envelope())

    def fail_ack(*args):
        assert len(dlqs(redis, entry_id)) == 1
        raise ConnectionError("synthetic-ack-error")

    client = Mock(wraps=redis)
    client.xack.side_effect = fail_ack
    assert consumer(stores, "qa-dlq-ack-error", handler=permanent, client=client).consume_once() == 0
    assert pending(redis, entry_id)
    [before] = dlqs(redis, entry_id)
    assert store.load(entry_id)["attempt_count"] == 1
    recover(consumer(stores, "qa-dlq-ack-recovered"), redis, entry_id)
    assert dlqs(redis, entry_id) == [before]
    assert before["reason_code"] == "permanent_handler_error"
    print("H: durable DLQ write before failed ACK; no duplicate on reclaim")


def test_concurrent_reclaim_and_duplicate_delivery(stores):
    database, redis, store, audit = stores
    item = envelope()
    first_id = abandoned(redis, item)
    second_id = publish_event(redis, item)
    gate = Barrier(2)

    def handle(event):
        gate.wait(timeout=10)
        return audit(event)

    # Make the original PEL entry eligible, then start only the reclaim path on the first worker.
    sleep((FAST.reclaim_idle_ms + 25) / 1000)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(consumer(stores, "qa-concurrent-reclaim", handler=handle).recover_once)
        worker = consumer(stores, "qa-concurrent-new", handler=handle)
        worker._next_scan = float("inf")
        second = executor.submit(worker.consume_once)
        assert (first.result(timeout=12), second.result(timeout=12)) == (1, 1)
    assert not pending(redis, first_id) and not pending(redis, second_id)
    assert len(audit_rows(database, item["event_id"])) == 1
    assert all(store.load(entry_id)["attempt_count"] == 1 for entry_id in (first_id, second_id))
    print("I: reclaim and duplicate new delivery concurrent; one business ledger row")


def test_active_entry_is_not_reclaimed_inside_handler_budget(stores):
    _, redis, _, audit = stores
    item = envelope()
    entry_id = abandoned(redis, item)
    entered, released = Event(), Event()
    policy = replace(FAST, reclaim_idle_ms=2000, handler_timeout_ms=1500)

    def hold(event):
        entered.set()
        assert released.wait(4)
        return audit(event)

    worker = consumer(stores, "qa-active", handler=hold, policy=policy)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(worker.process_entry, entry_id)
        try:
            assert entered.wait(3)
            assert consumer(stores, "qa-must-not-steal", policy=policy).recover_once() == 0
            [detail] = redis.xpending_range(BOOKING_STREAM, GROUP, entry_id, entry_id, 1)
            assert detail["consumer"] == "qa-active"
        finally:
            released.set()
        assert future.result(timeout=5)


def test_last_attempt_crash_can_ack_committed_audit(stores):
    database, redis, store, audit = stores
    item = envelope()
    entry_id = abandoned(redis, item)
    with store.guard(entry_id) as acquired:
        assert acquired
        store.save(entry_id, state="running", attempt_count=FAST.max_attempts)
        assert audit(item) == "processed"
    recover(consumer(stores, "qa-final-attempt-crash"), redis, entry_id)
    assert store.load(entry_id)["state"] == "ack" and not dlqs(redis, entry_id)
    assert len(audit_rows(database, item["event_id"])) == 1


def test_redis_and_postgres_outages_keep_pending(stores):
    database, redis, store, _ = stores
    item = envelope()
    redis_entry = abandoned(redis, item)
    dlq_count = redis.xlen(DLQ)
    worker = consumer(stores, "qa-server-recovery")
    command("stop", "redis")
    try:
        with pytest.raises(RedisError):
            worker.recover_once()
    finally:
        command("start", "redis")

    def redis_online():
        try:
            return redis.ping()
        except RedisError:
            return False

    wait_for(redis_online)
    assert pending(redis, redis_entry)
    assert redis.xlen(DLQ) == dlq_count
    recover(worker, redis, redis_entry)
    assert len(audit_rows(database, item["event_id"])) == 1

    item = envelope()
    pg_entry = abandoned(redis, item)
    command("stop", "postgres")
    try:
        assert worker.process_entry(pg_entry) is False
        assert pending(redis, pg_entry)
    finally:
        command("start", "postgres")

    def postgres_online():
        try:
            with database.session() as session:
                return session.scalar(text("SELECT 1")) == 1
        except SQLAlchemyError:
            return False

    wait_for(postgres_online)
    assert store.load(pg_entry) is None
    assert not audit_rows(database, item["event_id"])
    recover(worker, redis, pg_entry)
    assert len(audit_rows(database, item["event_id"])) == 1
    print("J: real Redis restart preserved PEL with AOF; real PostgreSQL outage left entry pending")
