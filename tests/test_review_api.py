"""Real Gateway/PostgreSQL review checks on the same isolated stack as core QA."""
from datetime import datetime, timezone
import json
from uuid import UUID, uuid4

import pytest

from test_core_api import (
    PROJECT, REGISTER, account, catalog, command, http, login, new_account, pair, sql, verify_isolated_gateway,
)

pytestmark = pytest.mark.skipif(not PROJECT.startswith("hotelgenie-phase2-"),
                                reason="Requires an isolated Phase 2 Compose project")


def apply_in_container(message):
    source = ("import json\nfrom wsgi import app\nfrom app.events import apply_moderation\n"
              f"message = json.loads({json.dumps(message)!r})\n"
              "print(apply_moderation(app.extensions['data'], message))\n")
    return command("exec", "-T", "review-service", "python", "-", source=source)


def moderated_event(review_id, outbox_event, **payload_changes):
    payload = dict(review_id=str(review_id), submission_event_id=outbox_event["event_id"],
                   submission_version=outbox_event["payload"]["submission_version"],
                   sentiment="positive", moderation_status="approved", reason="Integration test")
    payload.update(payload_changes)
    return dict(event_id=str(uuid4()), event_type="review.moderated", event_version=1,
                occurred_at=datetime.now(timezone.utc).isoformat(),
                correlation_id=outbox_event["correlation_id"],
                producer="ai-service", payload=payload)


def fetch_outbox_event(review_id):
    return json.loads(sql(f"""
        SELECT jsonb_build_object('event_id', id, 'event_type', event_type,
          'event_version', event_version, 'occurred_at', created_at,
          'correlation_id', correlation_id, 'producer', 'review-service', 'payload', payload)
        FROM review.outbox WHERE aggregate_id='{review_id}';
    """))


def seed_review_booking(account, catalog, start=-1, end=0, status="confirmed"):
    user, _ = account
    _, room = catalog
    booking_id = uuid4()
    cancelled = "now()" if status == "cancelled" else "NULL"
    inserted = sql(f"""
        WITH hotel_date AS (SELECT (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS today)
        INSERT INTO booking.bookings
            (id, user_id, room_id, check_in, check_out, guests,
             price_per_night_vnd, total_price_vnd, status, cancelled_at)
        SELECT '{booking_id}', '{UUID(user["id"])}', id, today + {start} - days.shift, today + {end} - days.shift, 1,
               price_per_night_vnd, ({end} - ({start})) * price_per_night_vnd,
               '{status}', {cancelled}
        FROM hotel.rooms CROSS JOIN hotel_date
        CROSS JOIN LATERAL (
            SELECT shift FROM generate_series(0, {1000 if end <= 0 else 0}) AS shift
            WHERE NOT EXISTS (
                SELECT 1 FROM booking.bookings b WHERE b.room_id = hotel.rooms.id
                  AND b.status = 'confirmed' AND '{status}' = 'confirmed'
                  AND daterange(b.check_in, b.check_out, '[)') &&
                      daterange(today + {start} - shift, today + {end} - shift, '[)')
            ) ORDER BY shift LIMIT 1
        ) days WHERE id = '{UUID(room["id"])}'
        RETURNING booking.bookings.id;
    """)
    assert inserted == str(booking_id)
    return inserted


def test_review_roundtrip_and_concurrent_replay(account, catalog):
    user, token = account
    hotel, _ = catalog
    path = f"/api/v1/hotels/{hotel['id']}/reviews"
    _, review, _ = http("POST", "/api/v1/reviews", 201, token=token,
                        body=dict(booking_id=seed_review_booking(account, catalog), hotel_id=hotel["id"], rating=5, content="Review integration test"))
    review_id = UUID(review["id"])
    assert review["user_id"] == user["id"] and review["moderation_status"] == "pending"
    # Query only the new row; the isolated volume may have previous test reviews.
    assert sql(f"SELECT count(*) FROM review.reviews WHERE id='{review_id}' AND moderation_status='pending';") == "1"
    event = fetch_outbox_event(review_id)
    assert event["payload"]["submission_version"] == 1
    # Pending review must never appear in the public approved listing.
    _, before_public, _ = http("GET", path + "?per_page=100")
    assert all(row["moderation_status"] == "approved" for row in before_public["data"])
    assert review["id"] not in {row["id"] for row in before_public["data"]}

    message = moderated_event(review_id, event)
    assert sorted(pair(lambda: apply_in_container(message), lambda: apply_in_container(message))) == [
        "applied", "duplicate",
    ]
    assert sql(f"SELECT count(*) FROM review.processed_events WHERE event_id='{UUID(message['event_id'])}';") == "1"
    assert sql(f"SELECT count(*) FROM review.outbox WHERE id='{UUID(event['event_id'])}';") == "1"
    assert sql(f"SELECT moderation_status FROM review.reviews WHERE id='{review_id}';") == "approved"
    _, public, _ = http("GET", path + "?per_page=100")
    assert all(row["moderation_status"] == "approved" for row in public["data"])
    approved_row = next(row for row in public["data"] if row["id"] == review["id"])
    assert approved_row["sentiment"] == "positive"

    # Huge page numbers beyond INT64 must return an empty 200 page instead of PostgreSQL OFFSET overflow 500.
    huge_page = 10**25
    _, overflow_safe, _ = http("GET", f"{path}?page={huge_page}&per_page=20")
    assert overflow_safe["data"] == []
    assert overflow_safe["pagination"]["page"] == huge_page
    assert overflow_safe["pagination"]["total"] >= 1

    # A second distinct moderation event must be treated as stale and must not overwrite approved state.
    stale_message = moderated_event(review_id, event, moderation_status="rejected",
                                    sentiment="negative", reason="Conflicting late moderation")
    assert apply_in_container(stale_message) == "stale"
    assert sql(f"SELECT moderation_status FROM review.reviews WHERE id='{review_id}';") == "approved"
    assert sql(
        f"SELECT count(*) FROM review.processed_events WHERE event_id='{UUID(stale_message['event_id'])}';"
    ) == "1"


def test_review_nonapproved_hidden_and_stale_ignored(account, catalog):
    _, token = account
    hotel, _ = catalog
    path = f"/api/v1/hotels/{hotel['id']}/reviews"
    _, review, _ = http("POST", "/api/v1/reviews", 201, token=token,
                        body=dict(booking_id=seed_review_booking(account, catalog, -3, -2), hotel_id=hotel["id"], rating=2, content="Needs manual review"))
    review_id = UUID(review["id"])
    event = fetch_outbox_event(review_id)
    flagged = moderated_event(review_id, event, moderation_status="flagged",
                              sentiment="negative", reason="Policy flag")
    assert apply_in_container(flagged) == "applied"
    assert sql(f"SELECT moderation_status FROM review.reviews WHERE id='{review_id}';") == "flagged"
    _, public, _ = http("GET", path + "?per_page=100")
    assert review["id"] not in {row["id"] for row in public["data"]}

    conflicting_approve = moderated_event(review_id, event, moderation_status="approved",
                                          sentiment="positive", reason="Stale approve")
    assert apply_in_container(conflicting_approve) == "stale"
    assert sql(f"SELECT moderation_status FROM review.reviews WHERE id='{review_id}';") == "flagged"
    _, public_after, _ = http("GET", path + "?per_page=100")
    assert review["id"] not in {row["id"] for row in public_after["data"]}


def test_review_auth_missing_hotel_and_input(account, catalog):
    _, token = account
    hotel, _ = catalog
    valid_body = dict(booking_id=str(uuid4()), hotel_id=hotel["id"], rating=4, content="Test")
    http("POST", "/api/v1/reviews", 401, body=valid_body)
    http("POST", "/api/v1/reviews", 401, body=valid_body, token="invalid.jwt.token")

    missing_body = {**valid_body, "hotel_id": str(uuid4())}
    http("POST", "/api/v1/reviews", 404, body=missing_body, token=token, code="NOT_FOUND")
    http("GET", f"/api/v1/hotels/{missing_body['hotel_id']}/reviews", 404, code="NOT_FOUND")

    http("POST", "/api/v1/reviews", 422, body={**valid_body, "rating": True}, token=token, code="INVALID_RATING")
    http("POST", "/api/v1/reviews", 422, body={**valid_body, "rating": 6}, token=token, code="INVALID_RATING")
    http("POST", "/api/v1/reviews", 422, body={**valid_body, "content": "   "}, token=token, code="INVALID_CONTENT")
    http("POST", "/api/v1/reviews", 400, body={**valid_body, "user_id": str(uuid4())}, token=token)
    http("POST", "/api/v1/reviews", 400, body={**valid_body, "hotel_id": "not-a-uuid"}, token=token)
    http("GET", f"/api/v1/hotels/{hotel['id']}/reviews?moderation_status=pending", 400)

def test_booking_eligibility_duplicate_race_and_private_history(account, catalog):
    hotel, _ = catalog
    _, token = account
    other = new_account()
    http("POST", REGISTER, 201, other)
    other_token = login(other)
    valid = seed_review_booking(account, catalog, -5, -4)
    body = dict(booking_id=valid, hotel_id=hotel["id"], rating=4, content="Verified stay")
    http("GET", "/api/v1/reviews/me", 401)
    http("POST", "/api/v1/reviews", 400, token=token,
         body={key: value for key, value in body.items() if key != "booking_id"})
    http("POST", "/api/v1/reviews", 409, token=other_token, body=body, code="BOOKING_NOT_ELIGIBLE")
    _, hotels, _ = http("GET", "/api/v1/hotels")
    different = next(row["id"] for row in hotels["data"] if row["id"] != hotel["id"])
    http("POST", "/api/v1/reviews", 409, token=token, body={**body, "hotel_id": different},
         code="BOOKING_NOT_ELIGIBLE")
    ineligible = []
    try:
        ineligible.append(seed_review_booking(account, catalog, -7, -6, "cancelled"))
        ineligible.append(seed_review_booking(account, catalog, 40, 41))
        ineligible.append(seed_review_booking(account, catalog, 0, 1))
        for booking in [str(uuid4()), *ineligible]:
            http("POST", "/api/v1/reviews", 409, token=token, body={**body, "booking_id": booking},
                 code="BOOKING_NOT_ELIGIBLE")
    finally:
        for booking in ineligible:
            sql(f"DELETE FROM booking.bookings WHERE id = '{UUID(booking)}'")

    def submit():
        return http("POST", "/api/v1/reviews", (201, 409), token=token, body=body)

    first, second = sorted(pair(submit, submit), key=lambda response: response[0])
    assert (first[0], second[0], second[1]["code"]) == (201, 409, "BOOKING_ALREADY_REVIEWED")
    assert first[1]["booking_id"] == valid
    assert sql(f"SELECT count(*) FROM review.reviews WHERE booking_id = '{UUID(valid)}'") == "1"
    assert sql(f"SELECT count(*) FROM review.outbox WHERE aggregate_id = '{UUID(first[1]['id'])}'") == "1"
    _, private, headers = http("GET", "/api/v1/reviews/me", token=token)
    assert private["data"] == [first[1]]
    assert headers["Cache-Control"] == "private, no-store"
    _, other_history, _ = http("GET", "/api/v1/reviews/me", token=other_token)
    assert other_history["data"] == []
    _, public, _ = http("GET", f"/api/v1/hotels/{hotel['id']}/reviews", token=other_token)
    assert first[1]["id"] not in {row["id"] for row in public["data"]}
