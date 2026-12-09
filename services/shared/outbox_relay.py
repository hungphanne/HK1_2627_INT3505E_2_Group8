"""Poll a service-owned PostgreSQL outbox and publish v1 Redis Stream events."""
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from math import isfinite
import os

from redis.exceptions import RedisError
from sqlalchemy import select, tuple_
from sqlalchemy.exc import SQLAlchemyError

from .redis_streams import (
    EVENT_STREAMS, InvalidEventError, RedisUnavailableError, initialize_consumer_groups, publish_event,
)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RelaySettings:
    batch_size: int = 20
    poll_interval: float = 1.0
    max_backoff: float = 15.0

    def __post_init__(self):
        if type(self.batch_size) is not int or not 1 <= self.batch_size <= 100:
            raise ValueError("OUTBOX_RELAY_BATCH_SIZE must be an integer between 1 and 100")
        if not isfinite(self.poll_interval) or self.poll_interval <= 0:
            raise ValueError("OUTBOX_RELAY_POLL_INTERVAL_SECONDS must be finite and positive")
        if not isfinite(self.max_backoff) or self.max_backoff < self.poll_interval:
            raise ValueError("OUTBOX_RELAY_MAX_BACKOFF_SECONDS must be finite and >= poll interval")

    @classmethod
    def from_env(cls):
        try:
            batch_size = int(os.getenv("OUTBOX_RELAY_BATCH_SIZE", "20"))
            poll_interval = float(os.getenv("OUTBOX_RELAY_POLL_INTERVAL_SECONDS", "1"))
            max_backoff = float(os.getenv("OUTBOX_RELAY_MAX_BACKOFF_SECONDS", "15"))
        except ValueError:
            raise ValueError("OUTBOX_RELAY settings must be numeric") from None
        return cls(batch_size, poll_interval, max_backoff)


def outbox_envelope(row, producer):
    """Map the existing outbox column layout to the v1 envelope."""
    return {
        "event_id": str(row.id),
        "event_type": row.event_type,
        "event_version": row.event_version,
        "occurred_at": row.created_at.astimezone(timezone.utc).isoformat(),
        "correlation_id": str(row.correlation_id),
        "producer": producer,
        "payload": row.payload,
    }


class OutboxRelay:
    """One poller per instance. Sessions and ORM model belong to the producing service."""

    def __init__(self, session_factory, model, client, *, producer, stream, settings):
        self.session_factory = session_factory
        self.model = model
        self.client = client
        self.producer = producer
        self.stream = stream
        self.settings = settings
        self._cursor = None

    def poll_once(self, stop=None):
        """Process one batch. Return scanned rows, including invalid rows left pending."""
        model = self.model
        query = (
            select(model).where(model.published_at.is_(None))
            .order_by(model.created_at, model.id).limit(self.settings.batch_size)
            .with_for_update(skip_locked=True)
        )
        if self._cursor is not None:
            query = query.where(tuple_(model.created_at, model.id) > self._cursor)

        cursor = None
        scanned = 0
        published = []
        redis_failure = None
        with self.session_factory.begin() as session:
            for row in session.scalars(query).all():
                if stop is not None and stop.is_set():
                    break
                context = {
                    "event_id": str(row.id),
                    "correlation_id": str(row.correlation_id),
                    "redis_stream": self.stream,
                }
                try:
                    event = outbox_envelope(row, self.producer)
                    if EVENT_STREAMS.get(event["event_type"]) != self.stream:
                        raise InvalidEventError("Event does not belong to the producer stream")
                    entry_id = publish_event(self.client, event)
                except InvalidEventError:
                    logger.error("outbox_invalid_event", extra=context)
                except (RedisUnavailableError, RedisError) as error:
                    logger.warning("outbox_publish_failed", extra={
                        **context, "error_type": type(error).__name__,
                    })
                    redis_failure = error
                    break
                else:
                    row.published_at = datetime.now(timezone.utc)
                    published.append({**context, "redis_entry_id": entry_id})
                cursor = row.created_at, row.id
                scanned += 1

        if cursor is not None or redis_failure is None:
            self._cursor = cursor
        for context in published:
            logger.info("outbox_published", extra=context)
        if redis_failure is not None:
            raise RedisUnavailableError("Outbox publish failed") from None
        return scanned

    def run(self, stop):
        """Poll until stop is set, with capped exponential backoff on dependency errors."""
        initialized = False
        backoff = self.settings.poll_interval
        while not stop.is_set():
            try:
                if not initialized:
                    initialize_consumer_groups(self.client, stream=self.stream)
                    initialized = True
                scanned = self.poll_once(stop)
            except (RedisUnavailableError, RedisError, SQLAlchemyError) as error:
                logger.warning("outbox_relay_backoff", extra={
                    "redis_stream": self.stream, "error_type": type(error).__name__,
                    "delay_seconds": backoff,
                })
                stop.wait(backoff)
                backoff = min(backoff * 2, self.settings.max_backoff)
            else:
                backoff = self.settings.poll_interval
                if scanned < self.settings.batch_size:
                    stop.wait(self.settings.poll_interval)
