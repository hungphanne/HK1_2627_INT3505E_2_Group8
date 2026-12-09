"""Schema-validated outbox events and a transport-independent moderation handler."""
from datetime import datetime, timezone
import json
from pathlib import Path
from uuid import UUID, uuid4

from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import select, text

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "event_schemas"
if not SCHEMA_DIR.is_dir():
    SCHEMA_DIR = Path(__file__).resolve().parents[3] / "docs" / "contracts" / "events"
VALIDATORS = {
    name: Draft202012Validator(json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8")),
                               format_checker=FormatChecker())
    for name in ("review.submitted", "review.moderated")
}
CONSUMER_NAME = "review-moderation-v1"


def submitted_event(review, correlation_id):
    event = dict(event_id=str(uuid4()), event_type="review.submitted", event_version=1,
                 occurred_at=review.created_at.isoformat(), correlation_id=str(correlation_id),
                 producer="review-service", payload=dict(
                     review_id=str(review.id), hotel_id=str(review.hotel_id), user_id=str(review.user_id),
                     content=review.content, rating=review.rating, submission_version=review.submission_version))
    VALIDATORS["review.submitted"].validate(event)
    return event


def apply_moderation(db, event, *, timeout_ms=None):
    """Commit before the caller ACKs. Exceptions require retry/DLQ, never ACK.

    Returns applied, duplicate, or stale. Missing reviews/submissions raise so
    transport can retry rather than discard an out-of-order event.
    Only a trusted worker may call this function; there is no public route.
    """
    VALIDATORS["review.moderated"].validate(event)
    payload = event["payload"]
    event_id, review_id = UUID(event["event_id"]), UUID(payload["review_id"])
    with db.session.begin() as session:
        if timeout_ms is not None:
            session.execute(text("SELECT set_config('statement_timeout', :timeout, true)"),
                            {"timeout": str(timeout_ms)})
        review = session.scalar(select(db.orm["Review"]).where(db.orm["Review"].id == review_id)
                                .with_for_update())
        if review is None:
            raise ValueError("Review is not available yet")
        identity = (CONSUMER_NAME, event_id)
        if session.get(db.orm["ProcessedEvent"], identity) is not None:
            return "duplicate"
        submission = session.get(db.orm["Outbox"], UUID(payload["submission_event_id"]))
        if (submission is None or submission.aggregate_id != review_id
                or submission.event_type != "review.submitted"
                or submission.payload.get("submission_version") != payload["submission_version"]):
            raise ValueError("Moderation does not match a persisted submission")
        result = "stale"
        if review.submission_version == payload["submission_version"] and review.moderation_status == "pending":
            review.moderation_status = payload["moderation_status"]
            review.sentiment = payload["sentiment"]
            review.moderation_reason = payload["reason"]
            review.moderated_at = datetime.now(timezone.utc)
            result = "applied"
        session.add(db.orm["ProcessedEvent"](consumer_name=CONSUMER_NAME, event_id=event_id))
    return result
