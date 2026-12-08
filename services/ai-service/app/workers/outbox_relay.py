from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
from typing import Protocol
import uuid

logger = logging.getLogger("ai-service.outbox-relay")


def _to_pg_uuid(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"hotelgenie:corr:{value}"))


@dataclass
class OutboxRecord:
    id: str
    aggregate_id: str
    correlation_id: str
    envelope: dict
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    published_at: datetime | None = None
    attempts: int = 0
    last_error: str | None = None


class ModerationStore(Protocol):
    def record_moderation_if_new(
        self, consumer_name: str, submitted_event_id: str, moderated_event: dict
    ) -> bool: ...

    def relay_pending(
        self, redis_client, output_stream: str, batch_size: int = 20
    ) -> int: ...


class InMemoryModerationStore:
    """In-memory atomic store for unit tests without PostgreSQL."""

    def __init__(self):
        self.processed_events: set[tuple[str, str]] = set()
        self.outbox: list[OutboxRecord] = []

    def record_moderation_if_new(
        self, consumer_name: str, submitted_event_id: str, moderated_event: dict
    ) -> bool:
        key = (consumer_name, submitted_event_id)
        if key in self.processed_events:
            return False
        self.processed_events.add(key)
        self.outbox.append(
            OutboxRecord(
                id=moderated_event["event_id"],
                aggregate_id=moderated_event["payload"]["review_id"],
                correlation_id=moderated_event["correlation_id"],
                envelope=moderated_event,
            )
        )
        return True

    def relay_pending(self, redis_client, output_stream: str, batch_size: int = 20) -> int:
        pending = [row for row in self.outbox if row.published_at is None][:batch_size]
        published = 0
        for row in pending:
            try:
                redis_client.xadd(
                    output_stream,
                    {"event": json.dumps(row.envelope, ensure_ascii=False)},
                )
            except Exception as exc:
                row.attempts += 1
                row.last_error = str(exc)[:300]
                logger.warning(
                    "outbox_relay_failed event_id=%s attempts=%s error=%s",
                    row.id,
                    row.attempts,
                    type(exc).__name__,
                )
                continue
            row.published_at = datetime.now(timezone.utc)
            row.last_error = None
            published += 1
            logger.info(
                "outbox_relay_published event_id=%s correlation_id=%s",
                row.id,
                row.correlation_id,
            )
        return published


class PostgresModerationStore:
    """PostgreSQL store persisting ai.processed_events and ai.outbox in one transaction."""

    def __init__(self, database):
        self.database = database

    def record_moderation_if_new(
        self, consumer_name: str, submitted_event_id: str, moderated_event: dict
    ) -> bool:
        from sqlalchemy import text

        outbox_id = moderated_event["event_id"]
        aggregate_id = moderated_event["payload"]["review_id"]
        corr_uuid = _to_pg_uuid(moderated_event["correlation_id"])
        payload_json = json.dumps(moderated_event, ensure_ascii=False)

        with self.database.engine.begin() as conn:
            inserted = conn.execute(
                text(
                    "INSERT INTO ai.processed_events (consumer_name, event_id) "
                    "VALUES (:consumer_name, CAST(:event_id AS uuid)) "
                    "ON CONFLICT (consumer_name, event_id) DO NOTHING "
                    "RETURNING event_id"
                ),
                {"consumer_name": consumer_name, "event_id": submitted_event_id},
            ).first()
            if inserted is None:
                return False

            conn.execute(
                text(
                    "INSERT INTO ai.outbox "
                    "(id, event_type, event_version, aggregate_id, correlation_id, payload) "
                    "VALUES (CAST(:id AS uuid), 'review.moderated', 1, "
                    "CAST(:aggregate_id AS uuid), CAST(:correlation_id AS uuid), CAST(:payload AS jsonb)) "
                    "ON CONFLICT (id) DO NOTHING"
                ),
                {
                    "id": outbox_id,
                    "aggregate_id": aggregate_id,
                    "correlation_id": corr_uuid,
                    "payload": payload_json,
                },
            )
            return True

    def relay_pending(self, redis_client, output_stream: str, batch_size: int = 20) -> int:
        from sqlalchemy import text

        published = 0
        with self.database.engine.begin() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, payload FROM ai.outbox "
                    "WHERE published_at IS NULL "
                    "ORDER BY created_at ASC, id ASC "
                    "LIMIT :batch_size "
                    "FOR UPDATE SKIP LOCKED"
                ),
                {"batch_size": batch_size},
            ).fetchall()

            for row_id, envelope in rows:
                envelope_dict = envelope if isinstance(envelope, dict) else json.loads(envelope)
                try:
                    redis_client.xadd(
                        output_stream,
                        {"event": json.dumps(envelope_dict, ensure_ascii=False)},
                    )
                except Exception as exc:
                    conn.execute(
                        text(
                            "UPDATE ai.outbox "
                            "SET attempts = attempts + 1, last_error = :last_error "
                            "WHERE id = :id"
                        ),
                        {"id": row_id, "last_error": str(exc)[:300]},
                    )
                    logger.warning(
                        "outbox_relay_failed event_id=%s error=%s",
                        row_id,
                        type(exc).__name__,
                    )
                    continue

                conn.execute(
                    text(
                        "UPDATE ai.outbox "
                        "SET published_at = now(), last_error = NULL "
                        "WHERE id = :id"
                    ),
                    {"id": row_id},
                )
                published += 1
                logger.info(
                    "outbox_relay_published event_id=%s correlation_id=%s",
                    row_id,
                    envelope_dict.get("correlation_id"),
                )
        return published


class AIOutboxRelay:
    """Publishes durable ai.outbox events to Redis Streams with stable event_id."""

    def __init__(
        self,
        store: ModerationStore,
        redis_client,
        output_stream: str = "hotelgenie:events:review-moderated",
        batch_size: int = 20,
    ):
        self.store = store
        self.redis = redis_client
        self.output_stream = output_stream
        self.batch_size = batch_size

    def relay_once(self) -> int:
        return self.store.relay_pending(
            redis_client=self.redis,
            output_stream=self.output_stream,
            batch_size=self.batch_size,
        )
