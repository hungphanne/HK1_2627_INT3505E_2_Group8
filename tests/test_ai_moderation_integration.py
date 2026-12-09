"""Integration tests for AI moderation consumer and outbox relay on Redis + PostgreSQL."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from time import monotonic, sleep
import types
from unittest.mock import Mock
from uuid import UUID, uuid4

import jsonschema
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import URL, func, select, text

ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = ROOT / "services"
AI_SERVICE_DIR = SERVICES_DIR / "ai-service"

for path in (str(SERVICES_DIR), str(AI_SERVICE_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

try:
    import shared.factory  # noqa: F401
except ModuleNotFoundError:
    stub_factory = types.ModuleType("shared.factory")
    stub_factory.create_service = lambda *args, **kwargs: None
    sys.modules["shared.factory"] = stub_factory

from app.adapters.gemini_moderation_fake import FakeModerationGeminiAdapter  # noqa: E402
from app.models import MODELS  # noqa: E402
from app.moderation_ports import AIProviderTimeoutError, AIProviderUnavailableError  # noqa: E402
from app.workers.moderation_handler import ReviewModerationHandler  # noqa: E402
from services.shared.database import Database  # noqa: E402
from services.shared.outbox_relay import OutboxRelay, RelaySettings  # noqa: E402
from services.shared.redis_streams import (  # noqa: E402
    REVIEW_MODERATED_STREAM,
    REVIEW_SUBMITTED_STREAM,
    STREAM_GROUPS,
    RedisSettings,
    create_redis_client,
    deserialize_event,
    dlq_stream,
    initialize_consumer_groups,
    publish_event,
)
from services.shared.stream_consumer import ConsumerSettings  # noqa: E402
from services.shared.stream_reliability import ReliabilitySettings, ReliableStreamConsumer  # noqa: E402
from services.shared.stream_retry_store import StreamRetryStore  # noqa: E402
from test_core_api import GATEWAY, PROJECT, command  # noqa: E402
from test_outbox_relay import loopback_port, redis_entries  # noqa: E402

GROUP = STREAM_GROUPS[REVIEW_SUBMITTED_STREAM]
DLQ = dlq_stream(GROUP)
MODERATED_SCHEMA = json.loads(
    (ROOT / "docs" / "contracts" / "events" / "review.moderated.schema.json").read_text(encoding="utf-8")
)
MODERATED_VALIDATOR = jsonschema.Draft202012Validator(MODERATED_SCHEMA)


def _submitted_event(*, event_id=None, correlation_id=None, review_id=None, content="Phòng sạch, rất hài lòng.", rating=5, version=1):
    return {
        "event_id": str(event_id or uuid4()),
        "event_type": "review.submitted",
        "event_version": 1,
        "occurred_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "correlation_id": str(correlation_id or uuid4()),
        "producer": "review-service",
        "payload": {
            "review_id": str(review_id or uuid4()),
            "hotel_id": "10000000-0000-4000-8000-000000000001",
            "user_id": str(uuid4()),
            "content": content,
            "rating": rating,
            "submission_version": version,
        },
    }


def _wait_until(predicate, timeout=12.0, interval=0.1):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        value = predicate()
        if value:
            return value
        sleep(interval)
    raise AssertionError("Timed out waiting for condition")


def _cleanup_ai_state(database, client):
    with database.session.begin() as session:
        session.execute(text("TRUNCATE ai.outbox, ai.processed_events, ai.stream_retry"))
    client.flushdb()


@pytest.fixture(scope="module")
def ai_stores():
    if not (PROJECT.startswith("hotelgenie-phase2-ai-moderation") or PROJECT.startswith("hotelgenie-phase2-")):
        pytest.skip("Use an isolated hotelgenie-phase2-* Compose project for AI moderation integration tests")
    assert GATEWAY == f"http://127.0.0.1:{loopback_port('gateway', 8080)}"
    postgres_port = loopback_port("postgres", 5432)
    redis_port = loopback_port("redis", 6379)
    password = command(
        "exec", "-T", "ai-service", "python", "-c", "import os; print(os.environ['DB_PASSWORD'])"
    )
    database = Database(
        URL.create(
            "postgresql+psycopg",
            username="hg_ai",
            password=password,
            host="127.0.0.1",
            port=postgres_port,
            database="hotelgenie",
        ),
        "ai",
        MODELS,
    )
    try:
        with create_redis_client(RedisSettings(f"redis://127.0.0.1:{redis_port}/0"), decode_responses=False) as client:
            with database.session() as session:
                assert session.scalar(text("SELECT current_user")) == "hg_ai"
            yield database, client
    finally:
        database.engine.dispose()


def _make_consumer(database, client, gemini_adapter, *, max_attempts=3, delays=(0.1, 0.2)):
    handler = ReviewModerationHandler(
        session_factory=database.session,
        processed_model=database.orm["ProcessedEvent"],
        outbox_model=database.orm["Outbox"],
        group=GROUP,
        gemini_adapter=gemini_adapter,
    )
    store = StreamRetryStore(database.session, database.orm["StreamRetry"].__table__, REVIEW_SUBMITTED_STREAM, GROUP)
    policy = ReliabilitySettings(
        max_attempts=max_attempts,
        reclaim_idle_ms=400,
        retry_delays=delays,
        reclaim_batch_size=10,
        scan_interval=0.05,
        handler_timeout_ms=200,
    )
    settings = ConsumerSettings(batch_size=10, block_ms=50)
    consumer = ReliableStreamConsumer(
        client,
        stream=REVIEW_SUBMITTED_STREAM,
        handlers={"review.submitted": handler},
        settings=settings,
        store=store,
        policy=policy,
        processed_check=handler.was_processed,
    )
    return consumer, handler


def test_compose_ai_consumer_and_relay_end_to_end(ai_stores):
    database, client = ai_stores
    _cleanup_ai_state(database, client)

    submitted = _submitted_event(content="Phòng hơi ồn, tôi không hài lòng.", rating=2)
    command("--profile", "consumer", "--profile", "relay", "up", "-d", "--no-deps", "ai-consumer", "ai-relay")
    try:
        initialize_consumer_groups(client, stream=REVIEW_SUBMITTED_STREAM)
        publish_event(client, submitted)

        def _moderated_published():
            entries = redis_entries(client, REVIEW_MODERATED_STREAM)
            return entries if entries else None

        entries = _wait_until(_moderated_published, timeout=15.0)
        assert len(entries) == 1
        published_envelope = deserialize_event(entries[0][1][b"event"])
        MODERATED_VALIDATOR.validate(published_envelope)
        assert published_envelope["correlation_id"] == submitted["correlation_id"]
        assert published_envelope["payload"]["submission_event_id"] == submitted["event_id"]
        assert published_envelope["payload"]["moderation_status"] == "approved"
        assert published_envelope["payload"]["sentiment"] == "negative"

        with database.session() as session:
            outbox_rows = session.scalars(select(database.orm["Outbox"])).all()
            assert len(outbox_rows) == 1
            assert str(outbox_rows[0].id) == published_envelope["event_id"]
            assert outbox_rows[0].published_at is not None
            assert session.get(database.orm["ProcessedEvent"], (GROUP, UUID(submitted["event_id"]))) is not None

        pending = client.xpending(REVIEW_SUBMITTED_STREAM, GROUP)
        assert pending["pending"] == 0
    finally:
        command("--profile", "consumer", "--profile", "relay", "stop", "ai-consumer", "ai-relay")


def test_replay_skips_gemini_and_acks_safely(ai_stores):
    database, client = ai_stores
    _cleanup_ai_state(database, client)
    initialize_consumer_groups(client, stream=REVIEW_SUBMITTED_STREAM)

    class SpyAdapter:
        def __init__(self):
            self.calls = 0

        def moderate_review(self, content: str, rating: int) -> dict:
            self.calls += 1
            return FakeModerationGeminiAdapter().moderate_review(content, rating)

    spy = SpyAdapter()
    consumer, _ = _make_consumer(database, client, spy)
    submitted = _submitted_event()

    publish_event(client, submitted)
    assert consumer.consume_once() == 1
    assert spy.calls == 1

    # Replay same event_id -> must skip Gemini and ACK cleanly without a second outbox row
    publish_event(client, submitted)
    assert consumer.consume_once() == 1
    assert spy.calls == 1
    assert client.xpending(REVIEW_SUBMITTED_STREAM, GROUP)["pending"] == 0

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(database.orm["Outbox"])) == 1
        assert session.scalar(select(func.count()).select_from(database.orm["ProcessedEvent"])) == 1


def test_ack_failure_recovers_without_rerunning_gemini_or_duplicating_outbox(ai_stores):
    database, client = ai_stores
    _cleanup_ai_state(database, client)
    initialize_consumer_groups(client, stream=REVIEW_SUBMITTED_STREAM)

    class SpyAdapter:
        def __init__(self):
            self.calls = 0

        def moderate_review(self, content: str, rating: int) -> dict:
            self.calls += 1
            return FakeModerationGeminiAdapter().moderate_review(content, rating)

    spy = SpyAdapter()
    failing_client = Mock(wraps=client)
    failing_client.register_script.side_effect = client.register_script
    failing_client.xack.side_effect = [RedisConnectionError("simulated xack network drop")]

    consumer_1, _ = _make_consumer(database, failing_client, spy)
    submitted = _submitted_event()
    entry_id = publish_event(client, submitted)

    with pytest.raises(RedisConnectionError):
        consumer_1.consume_once()
    assert spy.calls == 1
    assert client.xpending(REVIEW_SUBMITTED_STREAM, GROUP)["pending"] == 1

    # Restart/recover with healthy client: must ACK from durable 'ack' state without calling Gemini again
    consumer_2, _ = _make_consumer(database, client, spy)
    sleep(0.45)
    assert consumer_2.recover_once() >= 1
    assert spy.calls == 1
    assert client.xpending(REVIEW_SUBMITTED_STREAM, GROUP)["pending"] == 0

    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(database.orm["Outbox"])) == 1
        retry_row = session.get(database.orm["StreamRetry"], (REVIEW_SUBMITTED_STREAM, GROUP, entry_id))
        assert retry_row.state == "ack"


def test_provider_failure_schedules_retry_survives_restart_and_dead_letters(ai_stores):
    database, client = ai_stores
    _cleanup_ai_state(database, client)
    initialize_consumer_groups(client, stream=REVIEW_SUBMITTED_STREAM)

    class TimeoutOnceAdapter:
        def moderate_review(self, content: str, rating: int) -> dict:
            raise AIProviderTimeoutError("simulated timeout")

    # 1. Transient failure -> durable retry state survives consumer restart and recovers
    consumer_1, _ = _make_consumer(database, client, TimeoutOnceAdapter(), max_attempts=3, delays=(0.15, 0.2))
    submitted_1 = _submitted_event()
    entry_1 = publish_event(client, submitted_1)
    assert consumer_1.consume_once() == 0

    with database.session() as session:
        row = session.get(database.orm["StreamRetry"], (REVIEW_SUBMITTED_STREAM, GROUP, entry_1))
        assert row.state == "retry"
        assert row.attempt_count == 1
        assert session.scalar(select(func.count()).select_from(database.orm["Outbox"])) == 0

    sleep(0.25)
    consumer_2, _ = _make_consumer(database, client, FakeModerationGeminiAdapter(), max_attempts=3, delays=(0.15, 0.2))
    assert consumer_2.recover_once() == 1
    assert client.xpending(REVIEW_SUBMITTED_STREAM, GROUP)["pending"] == 0
    with database.session() as session:
        assert session.scalar(select(func.count()).select_from(database.orm["Outbox"])) == 1

    # 2. Persistent provider failure -> dead-lettered idempotently without creating an outbox row
    class AlwaysDownAdapter:
        def moderate_review(self, content: str, rating: int) -> dict:
            raise AIProviderUnavailableError("gemini down")

    consumer_3, _ = _make_consumer(database, client, AlwaysDownAdapter(), max_attempts=2, delays=(0.05,))
    submitted_2 = _submitted_event()
    entry_2 = publish_event(client, submitted_2)
    assert consumer_3.consume_once() == 0
    sleep(0.1)
    assert consumer_3.recover_once() == 1
    assert client.xpending(REVIEW_SUBMITTED_STREAM, GROUP)["pending"] == 0

    dlq_entries = redis_entries(client, DLQ)
    assert len(dlq_entries) == 1
    metadata = json.loads(dlq_entries[0][1][b"metadata"])
    assert metadata["source_stream"] == REVIEW_SUBMITTED_STREAM
    assert metadata["consumer_group"] == GROUP
    assert metadata["source_entry_id"] == entry_2
    assert metadata["event_id"] == submitted_2["event_id"]
    assert "content" not in metadata


def test_outbox_relay_retry_preserves_same_event_id_on_redis_failure(ai_stores):
    database, client = ai_stores
    _cleanup_ai_state(database, client)
    initialize_consumer_groups(client, stream=REVIEW_SUBMITTED_STREAM)

    consumer, _ = _make_consumer(database, client, FakeModerationGeminiAdapter())
    submitted = _submitted_event()
    publish_event(client, submitted)
    assert consumer.consume_once() == 1

    with database.session() as session:
        outbox_row = session.scalars(select(database.orm["Outbox"])).one()
        expected_id = str(outbox_row.id)
        assert outbox_row.published_at is None

    failing_redis = Mock(wraps=client)
    failing_redis.xadd.side_effect = [RedisConnectionError("redis down during relay")]
    relay_fail = OutboxRelay(
        database.session,
        database.orm["Outbox"],
        failing_redis,
        producer="ai-service",
        stream=REVIEW_MODERATED_STREAM,
        settings=RelaySettings(),
    )
    with pytest.raises(Exception):
        relay_fail.poll_once()

    with database.session() as session:
        outbox_row = session.scalars(select(database.orm["Outbox"])).one()
        assert outbox_row.published_at is None

    relay_ok = OutboxRelay(
        database.session,
        database.orm["Outbox"],
        create_redis_client(RedisSettings(client.connection_pool.connection_kwargs["host"] and f"redis://127.0.0.1:{loopback_port('redis', 6379)}/0")),
        producer="ai-service",
        stream=REVIEW_MODERATED_STREAM,
        settings=RelaySettings(),
    )
    relay_ok.poll_once()

    entries = redis_entries(client, REVIEW_MODERATED_STREAM)
    assert len(entries) == 1
    envelope = deserialize_event(entries[0][1][b"event"])
    MODERATED_VALIDATOR.validate(envelope)
    assert envelope["event_id"] == expected_id
    with database.session() as session:
        outbox_row = session.scalars(select(database.orm["Outbox"])).one()
        assert outbox_row.published_at is not None
