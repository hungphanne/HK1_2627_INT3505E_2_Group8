"""Review moderation handler wired to WP1 ReliableStreamConsumer and ai.outbox."""
import uuid
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert

from shared.stream_reliability import PermanentEventError, TransientEventError

from ..moderation_ports import AIProviderError, ModerationGeminiAdapter
from ..services.moderation_service import (
    ModerationEventValidationError,
    build_moderated_event_id,
    validate_moderation_result,
    validate_review_submitted_event,
)


def _to_pg_uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except (ValueError, TypeError):
        return uuid.uuid5(uuid.NAMESPACE_URL, f"hotelgenie:corr:{value}")


class ReviewModerationHandler:
    """Process review.submitted events into ai.processed_events + ai.outbox."""

    def __init__(
        self,
        session_factory,
        processed_model,
        outbox_model,
        group: str,
        gemini_adapter: ModerationGeminiAdapter,
    ):
        self.session_factory = session_factory
        self.processed_model = processed_model
        self.outbox_model = outbox_model
        self.group = group
        self.gemini_adapter = gemini_adapter

    def was_processed(self, event: dict) -> bool:
        """Check durable ai.processed_events ledger before calling Gemini or handling replay."""
        with self.session_factory() as session:
            return session.get(self.processed_model, (self.group, UUID(event["event_id"]))) is not None

    def __call__(self, event: dict) -> str:
        try:
            validated_event = validate_review_submitted_event(event)
        except ModerationEventValidationError as exc:
            raise PermanentEventError(str(exc)) from None

        submitted_uuid = UUID(validated_event["event_id"])
        if self.was_processed(validated_event):
            return "duplicate"

        payload = validated_event["payload"]
        try:
            raw_result = self.gemini_adapter.moderate_review(
                content=payload["content"],
                rating=payload["rating"],
            )
            result = validate_moderation_result(raw_result)
        except AIProviderError as exc:
            raise TransientEventError(type(exc).__name__) from None

        outbox_id = UUID(
            build_moderated_event_id(
                review_id=payload["review_id"],
                submission_version=payload["submission_version"],
                submission_event_id=validated_event["event_id"],
            )
        )
        outbox_payload = {
            "review_id": payload["review_id"],
            "submission_event_id": validated_event["event_id"],
            "submission_version": payload["submission_version"],
            "sentiment": result["sentiment"],
            "moderation_status": result["moderation_status"],
            "reason": result["reason"],
        }

        with self.session_factory.begin() as session:
            claimed = session.execute(
                insert(self.processed_model)
                .values(consumer_name=self.group, event_id=submitted_uuid)
                .on_conflict_do_nothing(index_elements=["consumer_name", "event_id"])
                .returning(self.processed_model.event_id)
            ).first()
            if claimed is None:
                return "duplicate"

            session.execute(
                insert(self.outbox_model)
                .values(
                    id=outbox_id,
                    event_type="review.moderated",
                    event_version=1,
                    aggregate_id=UUID(payload["review_id"]),
                    correlation_id=_to_pg_uuid(validated_event["correlation_id"]),
                    payload=outbox_payload,
                )
                .on_conflict_do_nothing(index_elements=["id"])
            )
        return "processed"
