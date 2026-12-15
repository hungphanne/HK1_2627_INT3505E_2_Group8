"""Review endpoints; persistence is restricted to the Review schema."""
from uuid import UUID, uuid4

from flask import current_app, g, jsonify
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from shared.internal import internal_request, unavailable
from shared.validation import InputError, body_fields, page_response, pagination, query_args, resource_id
from ..events import submitted_event
from ..hotel_client import require_hotel


def review_json(review, include_booking=False):
    result = dict(id=str(review.id), user_id=str(review.user_id), hotel_id=str(review.hotel_id),
                rating=review.rating, content=review.content, moderation_status=review.moderation_status,
                sentiment=review.sentiment, moderation_reason=review.moderation_reason,
                created_at=review.created_at.isoformat())

    if include_booking:
        result["booking_id"] = str(review.booking_id) if review.booking_id else None
    return result


def require_eligible_booking(booking_id, hotel_id):
    result = internal_request("booking-service", "POST",
                              f"/internal/v1/bookings/{booking_id}/review-eligibility",
                              {"user_id": str(g.user_id), "hotel_id": str(hotel_id)})
    if not isinstance(result, dict) or type(result.get("eligible")) is not bool:
        raise unavailable()
    if not result["eligible"]:
        raise InputError(409, "BOOKING_NOT_ELIGIBLE",
                         "An owned, confirmed booking at this hotel must have reached checkout")


def submit_review():
    body = body_fields("booking_id", "hotel_id", "rating", "content")
    booking_id = resource_id(body["booking_id"], 400)
    hotel_id = resource_id(body["hotel_id"], 400)
    rating, content = body["rating"], body["content"]
    if type(rating) is not int or not 1 <= rating <= 5:
        raise InputError(422, "INVALID_RATING", "Rating must be an integer from 1 to 5")
    if (not isinstance(content, str) or not 1 <= len(content) <= 3000 or not content.strip()
            or "\x00" in content or any("\ud800" <= char <= "\udfff" for char in content)):
        raise InputError(422, "INVALID_CONTENT", "Content must contain 1 to 3000 valid characters")
    require_hotel(hotel_id)
    require_eligible_booking(booking_id, hotel_id)
    db = current_app.extensions["data"]
    try:
        with db.session.begin() as session:
            review = db.orm["Review"](id=uuid4(), user_id=g.user_id, hotel_id=hotel_id,
                                      booking_id=booking_id,
                                      rating=rating, content=content, submission_version=1,
                                      moderation_status="pending")
            session.add(review)
            session.flush()
            event = submitted_event(review, g.request_id)
            session.add(db.orm["Outbox"](
                id=UUID(event["event_id"]), event_type=event["event_type"], event_version=1,
                aggregate_id=review.id, correlation_id=UUID(g.request_id),
                created_at=review.created_at, payload=event["payload"],
            ))
            response = jsonify(review_json(review, include_booking=True))
    except IntegrityError as error:
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == "reviews_booking_id_unique":
            raise InputError(409, "BOOKING_ALREADY_REVIEWED", "Booking already has a review") from None
        raise
    return response, 201


def list_reviews(hotel_id):
    hotel_id = resource_id(hotel_id)
    paging = pagination(query_args("page", "per_page"), maximum=100)
    require_hotel(hotel_id)
    db = current_app.extensions["data"]
    review = db.orm["Review"]
    return review_page(db, (review.hotel_id == hotel_id, review.moderation_status == "approved"), paging)


def list_my_reviews():
    db = current_app.extensions["data"]
    paging = pagination(query_args("page", "per_page"), maximum=100)
    response = review_page(db, (db.orm["Review"].user_id == g.user_id,), paging, include_booking=True)
    response.headers["Cache-Control"] = "private, no-store"
    return response


def review_page(db, criteria, paging, include_booking=False):
    page, per_page = paging
    review = db.orm["Review"]
    with db.session() as session:
        total = session.scalar(select(func.count()).select_from(review).where(*criteria))
        offset = (page - 1) * per_page
        rows = []
        if offset < total:
            rows = session.scalars(select(review).where(*criteria)
                                   .order_by(review.created_at.desc(), review.id.desc())
                                   .offset(offset).limit(min(per_page, total - offset))).all()
        return page_response(rows, page, per_page, lambda row: review_json(row, include_booking), total=total)

OPERATIONS = (
    ("listMyReviews", "GET", "/api/v1/reviews/me", "user", list_my_reviews),
    ("submitReview", "POST", "/api/v1/reviews", "user", submit_review),
    ("listApprovedReviews", "GET", "/api/v1/hotels/<hotel_id>/reviews", None, list_reviews),
)
