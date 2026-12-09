"""Durable AI moderation handler for the shared Redis consumer."""
from uuid import UUID

from sqlalchemy import func, select, text

from shared.redis_streams import InvalidEventError, validate_event
from shared.stream_reliability import PermanentEventError, TransientEventError

from ..moderation_ports import AIProviderError
from ..services.moderation_service import ModerationEventValidationError, moderate_review_event


class ModerationHandler:
    def __init__(self, database, adapter, group, timeout_ms):
        self.database = database
        self.adapter = adapter
        self.group = group
        self.timeout_ms = timeout_ms

    def was_processed(self, event):
        with self.database.session() as session:
            return session.get(
                self.database.orm["ProcessedEvent"], (self.group, UUID(event["event_id"]))
            ) is not None

    def __call__(self, event):
        event_id = UUID(event["event_id"])
        try:
            correlation_id = UUID(event["correlation_id"])
        except ValueError as error:
            raise PermanentEventError("Review correlation_id must fit the outbox UUID column") from error

        with self.database.session.begin() as session:
            session.execute(text("SELECT set_config('statement_timeout', :timeout, true)"),
                            {"timeout": str(self.timeout_ms)})
            # The shared transport locks each Redis entry. Also serialize duplicate UUIDs
            # delivered under different entry IDs, including across worker replicas.
            lock_key = f"{self.group}:{event_id}"
            if not session.scalar(select(func.pg_try_advisory_xact_lock(func.hashtextextended(lock_key, 0)))):
                raise TransientEventError("Moderation for this event is already in progress")
            ledger = self.database.orm["ProcessedEvent"]
            if session.get(ledger, (self.group, event_id)) is not None:
                return "duplicate"

            try:
                moderated = moderate_review_event(event, self.adapter)
                validate_event(moderated)
            except AIProviderError as error:
                raise TransientEventError("Moderation provider failed") from error
            except (InvalidEventError, ModerationEventValidationError) as error:
                raise PermanentEventError("Invalid moderation envelope") from error

            payload = moderated["payload"]
            session.add(ledger(consumer_name=self.group, event_id=event_id))
            session.add(self.database.orm["Outbox"](
                id=UUID(moderated["event_id"]),
                event_type=moderated["event_type"],
                event_version=moderated["event_version"],
                aggregate_id=UUID(payload["review_id"]),
                correlation_id=correlation_id,
                payload=payload,
            ))
        return "processed"
