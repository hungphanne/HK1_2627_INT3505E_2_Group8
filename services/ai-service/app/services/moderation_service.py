from datetime import datetime, timezone
import uuid

from ..moderation_ports import AIProviderResponseError, ModerationGeminiAdapter

EVENT_ENVELOPE_KEYS = frozenset({
    "event_id",
    "event_type",
    "event_version",
    "occurred_at",
    "correlation_id",
    "producer",
    "payload",
})
SUBMITTED_PAYLOAD_KEYS = frozenset({
    "review_id",
    "hotel_id",
    "user_id",
    "content",
    "rating",
    "submission_version",
})
MODERATION_RESULT_KEYS = frozenset({"sentiment", "moderation_status", "reason"})
VALID_SENTIMENTS = frozenset({"positive", "neutral", "negative"})
VALID_MODERATION_STATUSES = frozenset({"approved", "flagged", "rejected"})


class ModerationEventValidationError(ValueError):
    """Raised when an incoming review.submitted event violates the contract."""


def _require_uuid(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ModerationEventValidationError(f"{field_name} must be a UUID string")
    try:
        parsed = uuid.UUID(value)
    except ValueError as exc:
        raise ModerationEventValidationError(f"{field_name} must be a valid UUID") from exc
    return str(parsed)


def _require_int(value: object, field_name: str, minimum: int, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ModerationEventValidationError(f"{field_name} must be an integer")
    if value < minimum:
        raise ModerationEventValidationError(f"{field_name} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ModerationEventValidationError(f"{field_name} must be <= {maximum}")
    return value


def validate_review_submitted_event(event: object) -> dict:
    """Validate and normalize a review.submitted event against the event contract."""
    if not isinstance(event, dict):
        raise ModerationEventValidationError("Event must be a JSON object")

    missing = EVENT_ENVELOPE_KEYS - event.keys()
    extra = event.keys() - EVENT_ENVELOPE_KEYS
    if missing:
        raise ModerationEventValidationError(f"Missing event keys: {sorted(missing)}")
    if extra:
        raise ModerationEventValidationError(f"Unexpected event keys: {sorted(extra)}")

    event_id = _require_uuid(event["event_id"], "event_id")
    if event["event_type"] != "review.submitted":
        raise ModerationEventValidationError("event_type must be 'review.submitted'")
    if isinstance(event["event_version"], bool) or event["event_version"] != 1:
        raise ModerationEventValidationError("event_version must be 1")
    if not isinstance(event["occurred_at"], str) or not event["occurred_at"].strip():
        raise ModerationEventValidationError("occurred_at must be a non-empty string")
    if not isinstance(event["correlation_id"], str) or not event["correlation_id"].strip():
        raise ModerationEventValidationError("correlation_id must be a non-empty string")
    if event["producer"] != "review-service":
        raise ModerationEventValidationError("producer must be 'review-service'")

    payload = event["payload"]
    if not isinstance(payload, dict):
        raise ModerationEventValidationError("payload must be a JSON object")
    missing_payload = SUBMITTED_PAYLOAD_KEYS - payload.keys()
    extra_payload = payload.keys() - SUBMITTED_PAYLOAD_KEYS
    if missing_payload:
        raise ModerationEventValidationError(f"Missing payload keys: {sorted(missing_payload)}")
    if extra_payload:
        raise ModerationEventValidationError(f"Unexpected payload keys: {sorted(extra_payload)}")

    content = payload["content"]
    if not isinstance(content, str) or not content.strip():
        raise ModerationEventValidationError("payload.content must be a non-empty string")

    return {
        "event_id": event_id,
        "event_type": "review.submitted",
        "event_version": 1,
        "occurred_at": event["occurred_at"].strip(),
        "correlation_id": event["correlation_id"].strip(),
        "producer": "review-service",
        "payload": {
            "review_id": _require_uuid(payload["review_id"], "payload.review_id"),
            "hotel_id": _require_uuid(payload["hotel_id"], "payload.hotel_id"),
            "user_id": _require_uuid(payload["user_id"], "payload.user_id"),
            "content": content,
            "rating": _require_int(payload["rating"], "payload.rating", minimum=1, maximum=5),
            "submission_version": _require_int(
                payload["submission_version"], "payload.submission_version", minimum=1
            ),
        },
    }


def validate_moderation_result(raw: object) -> dict:
    """Validate internal AI moderation DTO against moderation-result.schema.json."""
    if not isinstance(raw, dict):
        raise AIProviderResponseError("AI moderation output must be a JSON object")
    if set(raw.keys()) != MODERATION_RESULT_KEYS:
        raise AIProviderResponseError("AI moderation output keys do not match schema")

    sentiment = raw["sentiment"]
    moderation_status = raw["moderation_status"]
    reason = raw["reason"]

    if sentiment not in VALID_SENTIMENTS:
        raise AIProviderResponseError(f"Invalid sentiment: {sentiment!r}")
    if moderation_status not in VALID_MODERATION_STATUSES:
        raise AIProviderResponseError(f"Invalid moderation_status: {moderation_status!r}")
    if not isinstance(reason, str):
        raise AIProviderResponseError("reason must be a string")
    reason_clean = reason.strip()
    if not (1 <= len(reason_clean) <= 200):
        raise AIProviderResponseError("reason length must be between 1 and 200 characters")

    return {
        "sentiment": sentiment,
        "moderation_status": moderation_status,
        "reason": reason_clean,
    }


def build_moderated_event_id(review_id: str, submission_version: int, submission_event_id: str) -> str:
    """Return a deterministic UUIDv5 so retries after crash emit the same event identity."""
    seed = f"hotelgenie:review.moderated:{review_id}:{submission_version}:{submission_event_id}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))


def moderate_review_event(
    submitted_event: dict,
    gemini_adapter: ModerationGeminiAdapter,
    now: datetime | None = None,
) -> dict:
    """Validate review.submitted, run moderation adapter, and return review.moderated event."""
    validated_event = validate_review_submitted_event(submitted_event)
    payload = validated_event["payload"]

    raw_result = gemini_adapter.moderate_review(
        content=payload["content"],
        rating=payload["rating"],
    )
    result = validate_moderation_result(raw_result)

    timestamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    occurred_at = timestamp.isoformat().replace("+00:00", "Z")

    return {
        "event_id": build_moderated_event_id(
            review_id=payload["review_id"],
            submission_version=payload["submission_version"],
            submission_event_id=validated_event["event_id"],
        ),
        "event_type": "review.moderated",
        "event_version": 1,
        "occurred_at": occurred_at,
        "correlation_id": validated_event["correlation_id"],
        "producer": "ai-service",
        "payload": {
            "review_id": payload["review_id"],
            "submission_event_id": validated_event["event_id"],
            "submission_version": payload["submission_version"],
            "sentiment": result["sentiment"],
            "moderation_status": result["moderation_status"],
            "reason": result["reason"],
        },
    }
