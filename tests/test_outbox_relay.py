"""Booking relay unit tests and integration tests against a fresh Compose project."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import re
import socket
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import URL, event, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from services.shared.database import Database
from services.shared.outbox_relay import OutboxRelay, RelaySettings, outbox_envelope
from services.shared.redis_streams import (
    BOOKING_STREAM, EVENT_FIELD, STREAM_GROUPS, RedisSettings, RedisUnavailableError,
    create_redis_client, deserialize_event,
)
from test_core_api import (
    BOOKINGS, GATEWAY, HOTELS, ME, PROJECT, REGISTER, command, http, login, new_account, stay,
)


def test_relay_environment(monkeypatch):
    for name, value in (
        ("OUTBOX_RELAY_BATCH_SIZE", "3"),
        ("OUTBOX_RELAY_POLL_INTERVAL_SECONDS", "0.2"),
        ("OUTBOX_RELAY_MAX_BACKOFF_SECONDS", "0.8"),
    ):
        monkeypatch.setenv(name, value)
    assert RelaySettings.from_env() == RelaySettings(3, 0.2, 0.8)


@pytest.mark.parametrize("values", [(0, 1, 2), (101, 1, 2), (1, float("nan"), 2), (1, 2, 1)])
def test_relay_invalid_settings(values):
    with pytest.raises(ValueError, match="OUTBOX_RELAY"):
        RelaySettings(*values)


def test_capped_backoff_recovers_and_stops(monkeypatch):
    monkeypatch.setattr("services.shared.outbox_relay.initialize_consumer_groups", Mock())
    relay = OutboxRelay(None, None, None, producer="booking-service", stream=BOOKING_STREAM,
                        settings=RelaySettings(3, 0.5, 1.0))
    relay.poll_once = Mock(side_effect=[RedisUnavailableError(), RedisUnavailableError(),
                                      RedisUnavailableError(), 0])
    stop = Mock()
    stop.is_set.side_effect = [False, False, False, False, True]
    relay.run(stop)
    assert [call.args[0] for call in stop.wait.call_args_list] == [0.5, 1.0, 1.0, 0.5]


def loopback_port(service, container_port):
    address = command("port", service, str(container_port))
    assert re.fullmatch(r"127\.0\.0\.1:[0-9]+", address)
    return int(address.rsplit(":", 1)[1])


@pytest.fixture(scope="module")
def stores():
    if not PROJECT.startswith("hotelgenie-phase2-relay-"):
        pytest.skip("Use a fresh hotelgenie-phase2-relay-* Compose project")
    assert GATEWAY == f"http://127.0.0.1:{loopback_port('gateway', 8080)}"
    postgres_port = loopback_port("postgres", 5432)
    redis_port = loopback_port("redis", 6379)
    password = command("exec", "-T", "booking-service", "python", "-c",
                       "import os; print(os.environ['DB_PASSWORD'])")
    database = Database(
        URL.create("postgresql+psycopg", username="hg_booking", password=password,
                   host="127.0.0.1", port=postgres_port, database="hotelgenie"),
        "booking", {"Outbox": "outbox", "Booking": "bookings"},
    )
    try:
        with create_redis_client(RedisSettings(f"redis://127.0.0.1:{redis_port}/0")) as client:
            with database.session() as session:
                assert session.scalar(text("SELECT current_user")) == "hg_booking"
                assert not session.scalar(select(func.count()).select_from(database.orm["Outbox"]))
            assert client.dbsize() == 0
            yield database, client
    finally:
        database.engine.dispose()


def new_relay(stores, *, client=None, factory=None, batch_size=20):
    database, redis = stores
    return OutboxRelay(
        factory if factory is not None else database.session, database.orm["Outbox"],
        redis if client is None else client, producer="booking-service", stream=BOOKING_STREAM,
        settings=RelaySettings(batch_size=batch_size),
    )


def published_at(database, event_id):
    with database.session() as session:
        return session.get(database.orm["Outbox"], event_id).published_at


def redis_entries(client, event_id):
    entries = [(entry_id, deserialize_event(fields[EVENT_FIELD]))
               for entry_id, fields in client.xrange(BOOKING_STREAM)]
    return [(entry_id, item) for entry_id, item in entries if item["event_id"] == str(event_id)]


def create_booking(offset):
    account = new_account()
    http("POST", REGISTER, 201, account)
    token = login(account)
    _, user, _ = http("GET", ME, token=token)
    _, hotels, _ = http("GET", HOTELS)
    _, rooms, _ = http("GET", f"{HOTELS}/{hotels['data'][0]['id']}/rooms?guests=2")
    _, booking, _ = http("POST", BOOKINGS, 201, stay(rooms["data"][0], offset=offset), token, str(uuid4()))
    assert booking["user_id"] == user["id"]
    return booking, token


def booking_event(database, booking_id, event_type):
    model = database.orm["Outbox"]
    with database.session() as session:
        row = session.scalars(select(model).where(
            model.aggregate_id == booking_id, model.event_type == event_type,
        )).one()
        assert row.published_at is None
        return row.id, outbox_envelope(row, "booking-service")


def wait_until_published(database, event_id):
    deadline = monotonic() + 15
    while monotonic() < deadline:
        marker = published_at(database, event_id)
        if marker is not None:
            return
        sleep(0.1)
    pytest.fail("Booking relay did not commit published_at")


def test_worker_publishes_created_and_cancelled(stores):
    database, client = stores
    booking, token = create_booking(40)
    created_id, created = booking_event(database, booking["id"], "booking.created")
    assert redis_entries(client, created_id) == []
    http("PATCH", f"{BOOKINGS}/{booking['id']}", body={"status": "cancelled"}, token=token)
    cancelled_id, cancelled = booking_event(database, booking["id"], "booking.cancelled")
    assert cancelled["payload"] == {
        "booking_id": booking["id"], "user_id": booking["user_id"],
        "room_id": booking["room_id"], "status": "cancelled",
    }

    command("up", "-d", "--no-deps", "booking-relay")
    try:
        wait_until_published(database, cancelled_id)
        for event_id, expected in ((created_id, created), (cancelled_id, cancelled)):
            assert published_at(database, event_id) is not None
            [(entry_id, envelope)] = redis_entries(client, event_id)
            assert envelope == expected
            assert entry_id != str(event_id)
        [group] = client.xinfo_groups(BOOKING_STREAM)
        assert group["name"] == STREAM_GROUPS[BOOKING_STREAM]
        assert group["last-delivered-id"] == "0-0"
    finally:
        command("stop", "booking-relay")
    logs = command("logs", "--no-color", "--no-log-prefix", "booking-relay")
    structured = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
    assert any(item["message"] == "booking_relay_stopped" for item in structured)
    for event_id in (created_id, cancelled_id):
        [item] = [item for item in structured if item.get("event_id") == str(event_id)]
        assert item["message"] == "outbox_published"
        assert {"correlation_id", "redis_entry_id"} <= item.keys()
    print("A/B: PostgreSQL pending -> published, Redis 2 schema-valid entries, group 0-0, SIGTERM exit")


def insert_outbox(database, *, payload=None, created_at=None):
    event_id = uuid4()
    booking_id, user_id, room_id = (uuid4() for _ in range(3))
    if payload is None:
        payload = {
            "booking_id": str(booking_id), "user_id": str(user_id), "room_id": str(room_id),
            "status": "cancelled",
        }
    with database.session.begin() as session:
        session.add(database.orm["Outbox"](
            id=event_id, aggregate_id=booking_id, event_type="booking.cancelled",
            event_version=1, correlation_id=uuid4(), payload=payload,
            created_at=created_at if created_at is not None else datetime.now(timezone.utc),
        ))
    return event_id


def test_redis_unavailable_then_recovers(stores):
    database, client = stores
    event_id = insert_outbox(database)
    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0))
        settings = RedisSettings(f"redis://127.0.0.1:{endpoint.getsockname()[1]}/0", 0.2, 0.2)
        with create_redis_client(settings) as unavailable:
            relay = new_relay(stores, client=unavailable)
            with pytest.raises(RedisUnavailableError):
                relay.poll_once()
    assert published_at(database, event_id) is None
    assert redis_entries(client, event_id) == []
    relay.client = client
    assert relay.poll_once() == 1
    assert published_at(database, event_id) is not None
    assert len(redis_entries(client, event_id)) == 1
    print("C: failed XADD kept marker NULL and stream empty for UUID; recovery published once")


def test_commit_failure_after_xadd_replays_same_uuid(stores):
    database, client = stores
    booking, _ = create_booking(50)
    event_id, envelope = booking_event(database, booking["id"], "booking.created")

    class FailingCommit(Session):
        pass

    @event.listens_for(FailingCommit, "before_commit")
    def abort_commit(session):
        session.flush()
        session.execute(text("SELECT 1 / 0"))

    with pytest.raises(DBAPIError):
        new_relay(stores, factory=sessionmaker(database.engine, class_=FailingCommit)).poll_once()
    assert published_at(database, event_id) is None
    assert [item for _, item in redis_entries(client, event_id)] == [envelope]

    assert new_relay(stores).poll_once() == 1
    assert published_at(database, event_id) is not None
    [(first_id, first), (second_id, second)] = redis_entries(client, event_id)
    assert first_id != second_id
    assert first == second == envelope
    model = database.orm["Booking"]
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(model).where(model.id == booking["id"])) == 1
    print("D: failed PostgreSQL commit rolled back marker; 2 Redis entries, same UUID/payload, 1 booking")


def test_concurrent_relays_skip_locked_row(stores):
    database, client = stores
    created_at = datetime.now(timezone.utc)
    first, second = sorted(insert_outbox(database, created_at=created_at) for _ in range(2))
    entered, release = Event(), Event()

    def pause_xadd(*args, **kwargs):
        entered.set()
        if not release.wait(8):
            raise AssertionError("Second relay did not finish while first held a lock")
        return client.xadd(*args, **kwargs)

    blocking = Mock(xadd=pause_xadd)
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(new_relay(stores, client=blocking, batch_size=1).poll_once)
        try:
            assert entered.wait(5)
            assert new_relay(stores).poll_once() == 1
            assert published_at(database, first) is None
            assert redis_entries(client, first) == []
            assert published_at(database, second) is not None
            assert len(redis_entries(client, second)) == 1
        finally:
            release.set()
        assert future.result(timeout=8) == 1
    assert published_at(database, first) is not None
    assert len(redis_entries(client, first)) == 1
    print("E: second relay published next row while first held lock; each UUID published once")


def test_invalid_pending_rows_do_not_starve_later_batches(stores, caplog):
    database, client = stores
    bad = [insert_outbox(database, payload={"private": "synthetic-sensitive-value"}) for _ in range(2)]
    good = insert_outbox(database)
    relay = new_relay(stores, batch_size=1)
    assert [relay.poll_once() for _ in range(3)] == [1, 1, 1]
    assert published_at(database, good) is not None
    assert len(redis_entries(client, good)) == 1
    assert {item.event_id for item in caplog.records if item.message == "outbox_invalid_event"} == {
        str(event_id) for event_id in bad
    }
    for event_id in bad:
        assert published_at(database, event_id) is None
        assert redis_entries(client, event_id) == []
    assert "synthetic-sensitive-value" not in caplog.text
    print("F: two invalid rows retained as pending, no Redis entries; next valid batch published")
