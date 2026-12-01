"""Real Gateway/PostgreSQL review checks on the same isolated stack as core QA."""
from datetime import datetime, timezone
import json
from uuid import UUID, uuid4

import pytest

from test_core_api import (
    PROJECT, account, catalog, command, http, pair, sql, verify_isolated_gateway,
)

pytestmark = pytest.mark.skipif(not PROJECT.startswith("hotelgenie-phase2-"),
                                reason="Requires an isolated Phase 2 Compose project")


def test_review_roundtrip_and_concurrent_replay(account, catalog):
    user, token = account
    hotel, _ = catalog
    path = f"/api/v1/hotels/{hotel['id']}/reviews"
    _, review, _ = http("POST", "/api/v1/reviews", 201, token=token,
                        body=dict(hotel_id=hotel["id"], rating=5, content="Review integration test"))
    review_id = UUID(review["id"])
    assert review["user_id"] == user["id"] and review["moderation_status"] == "pending"
    # Query only the new row; the isolated volume may have previous test reviews.
    assert sql(f"SELECT count(*) FROM review.reviews WHERE id='{review_id}' AND moderation_status='pending';") == "1"
    event = json.loads(sql(f"""
        SELECT jsonb_build_object('event_id', id, 'event_type', event_type,
          'event_version', event_version, 'occurred_at', created_at,
          'correlation_id', correlation_id, 'producer', 'review-service', 'payload', payload)
        FROM review.outbox WHERE aggregate_id='{review_id}';
    """))
    assert event["payload"]["submission_version"] == 1
    message = dict(event_id=str(uuid4()), event_type="review.moderated", event_version=1,
                   occurred_at=datetime.now(timezone.utc).isoformat(), correlation_id=event["correlation_id"],
                   producer="ai-service", payload=dict(review_id=str(review_id),
                       submission_event_id=event["event_id"], submission_version=1, sentiment="positive",
                       moderation_status="approved", reason="Integration test"))
    source = ("import json\nfrom wsgi import app\nfrom app.events import apply_moderation\n"
              f"message = json.loads({json.dumps(message)!r})\n"
              "print(apply_moderation(app.extensions['data'], message))\n")

    def consume():
        return command("exec", "-T", "review-service", "python", "-", source=source)

    assert sorted(pair(consume, consume)) == ["applied", "duplicate"]
    assert sql(f"SELECT count(*) FROM review.processed_events WHERE event_id='{UUID(message['event_id'])}';") == "1"
    _, public, _ = http("GET", path + "?per_page=100")
    assert all(row["moderation_status"] == "approved" for row in public["data"])
    assert sql(f"SELECT moderation_status FROM review.reviews WHERE id='{review_id}';") == "approved"


def test_review_missing_hotel_and_input(account):
    _, token = account
    body = dict(hotel_id=str(uuid4()), rating=4, content="Test")
    http("POST", "/api/v1/reviews", 404, body=body, token=token, code="NOT_FOUND")
    http("GET", f"/api/v1/hotels/{body['hotel_id']}/reviews", 404, code="NOT_FOUND")
    http("POST", "/api/v1/reviews", 422, body={**body, "rating": True}, token=token)
    http("POST", "/api/v1/reviews", 400, body={**body, "user_id": str(uuid4())}, token=token)
