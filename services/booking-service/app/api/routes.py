from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from uuid import UUID, uuid4

from flask import current_app, g, jsonify, request
from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from shared.internal import BIGINT_MAX, room_snapshot, unavailable
from shared.validation import (
    InputError, body_fields, hotel_today, page_response, pagination, query_args, resource_id, stay_dates,
)

BOOKING_PATH = "/api/v1/bookings"
ROOM_LOCK_NAMESPACE = 0x424F4F4B  # "BOOK" in PostgreSQL's two-int advisory lock space.
SCHEMA_DIR = Path(__file__).resolve().parents[2] / "event_schemas"
if not SCHEMA_DIR.is_dir():
    SCHEMA_DIR = Path(__file__).resolve().parents[4] / "docs" / "contracts" / "events"
EVENT_VALIDATORS = {
    name: Draft202012Validator(
        json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8")), format_checker=FormatChecker()
    )
    for name in ("booking.created", "booking.cancelled")
}


def booking_json(booking):
    return dict(id=str(booking.id), user_id=str(booking.user_id), room_id=str(booking.room_id),
                check_in=booking.check_in.isoformat(), check_out=booking.check_out.isoformat(),
                guests=booking.guests, total_price_vnd=booking.total_price_vnd, status=booking.status,
                created_at=booking.created_at.isoformat())


def append_event(session, outbox, booking, event_type):
    event_id, correlation_id = uuid4(), UUID(g.request_id)
    payload = dict(booking_id=str(booking.id), user_id=str(booking.user_id),
                   room_id=str(booking.room_id), status=booking.status)
    occurred = booking.created_at
    if event_type == "booking.created":
        payload.update(check_in=booking.check_in.isoformat(), check_out=booking.check_out.isoformat(),
                       total_price_vnd=booking.total_price_vnd)
    else:
        occurred = booking.cancelled_at
    EVENT_VALIDATORS[event_type].validate(dict(
        event_id=str(event_id), event_type=event_type, event_version=1, occurred_at=occurred.isoformat(),
        correlation_id=str(correlation_id), producer="booking-service", payload=payload,
    ))
    session.add(outbox(id=event_id, event_type=event_type, event_version=1, aggregate_id=booking.id,
                       correlation_id=correlation_id, created_at=occurred, payload=payload))


def creation_response(body, status, replay=False):
    response = jsonify(body)
    response.status_code = status
    response.headers["Location"] = f"{BOOKING_PATH}/{body['id']}"
    if replay:
        response.headers["Idempotent-Replayed"] = "true"
    return response


def create_booking():
    key = request.headers.get("Idempotency-Key", "")
    if not 8 <= len(key) <= 128 or not key.strip():
        raise InputError(detail="Idempotency-Key must contain 8 to 128 characters")
    body = body_fields("room_id", "check_in", "check_out", "guests")
    room_id = resource_id(body["room_id"], 400)
    start, end = stay_dates(body["check_in"], body["check_out"], 422)
    guests = body["guests"]
    if type(guests) is not int or guests < 1:
        raise InputError(422, "INVALID_GUESTS", "Guests must be a positive integer")
    payload_hash = sha256(json.dumps(
        [str(room_id), start.isoformat(), end.isoformat(), guests], separators=(",", ":")
    ).encode()).hexdigest()
    db = current_app.extensions["data"]
    booking_type, idem, outbox = (db.orm[name] for name in ("Booking", "IdempotencyKey", "Outbox"))
    identity = (g.user_id, BOOKING_PATH, key)
    try:
        with db.session.begin() as session:
            # Serializes a scoped key even when its row does not exist yet. PostgreSQL releases it on rollback/commit.
            lock_key = json.dumps([str(g.user_id), BOOKING_PATH, key], separators=(",", ":"))
            session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(lock_key, 0))))
            saved = session.get(idem, identity)
            if saved is not None:
                if saved.request_hash != payload_hash:
                    raise InputError(409, "IDEMPOTENCY_KEY_REUSED", "Key was used with a different request")
                return creation_response(saved.response_body, saved.response_status, replay=True)

            if start < hotel_today():
                raise InputError(422, "PAST_CHECK_IN", "Check-in cannot be in the past")
            room = room_snapshot(room_id)
            if not room["active"]:
                raise InputError(422, "ROOM_INACTIVE", "Room is inactive")
            if guests > room["capacity"]:
                raise InputError(422, "CAPACITY_EXCEEDED", "Guest count exceeds room capacity")
            price = room["price_per_night_vnd"]
            total = (end - start).days * price
            if total > BIGINT_MAX:
                raise InputError(422, "PRICE_LIMIT_EXCEEDED", "Booking total exceeds the supported amount")

            booking = booking_type(user_id=g.user_id, room_id=room_id, check_in=start, check_out=end,
                                   guests=guests, price_per_night_vnd=price, total_price_vnd=total)
            # Lock order: idempotency, then room. Serialize competing GiST inserts until commit/rollback.
            session.execute(select(func.pg_advisory_xact_lock(ROOM_LOCK_NAMESPACE, func.hashtext(str(room_id)))))
            session.add(booking)
            session.flush()
            result = booking_json(booking)
            session.add(idem(user_id=g.user_id, route=BOOKING_PATH, idempotency_key=key,
                             request_hash=payload_hash, booking_id=booking.id, response_status=201,
                             response_body=result))
            append_event(session, outbox, booking, "booking.created")
    except IntegrityError as error:
        if (getattr(error.orig, "sqlstate", None) == "23P01" and
                getattr(getattr(error.orig, "diag", None), "constraint_name", None)
                == "no_overlapping_confirmed_booking"):
            raise InputError(409, "BOOKING_OVERLAP", "Room is already booked for these dates") from None
        raise
    return creation_response(result, 201)


def owned_booking(session, model, booking_id, lock=False):
    query = select(model).where(model.id == booking_id, model.user_id == g.user_id)
    booking = session.scalar(query.with_for_update() if lock else query)
    if booking is None:
        raise InputError(404, "NOT_FOUND", "Booking not found")
    return booking


def get_booking(booking_id):
    booking_id = resource_id(booking_id)
    db = current_app.extensions["data"]
    with db.session() as session:
        return jsonify(booking_json(owned_booking(session, db.orm["Booking"], booking_id)))


def list_bookings():
    page, per_page = pagination(query_args("page", "per_page"), maximum=100)
    db = current_app.extensions["data"]
    model = db.orm["Booking"]
    with db.session() as session:
        owner = model.user_id == g.user_id
        total = session.scalar(select(func.count()).select_from(model).where(owner))
        offset = (page - 1) * per_page
        rows = []
        if offset < total:
            rows = session.scalars(select(model).where(owner).order_by(model.created_at.desc(), model.id.desc())
                                   .offset(offset).limit(min(per_page, total - offset))).all()
        return page_response(rows, page, per_page, booking_json, total)


def cancel_booking(booking_id):
    booking_id = resource_id(booking_id)
    if body_fields("status")["status"] != "cancelled":
        raise InputError(422, "INVALID_STATUS", "Only the cancelled state is accepted")
    db = current_app.extensions["data"]
    with db.session.begin() as session:
        booking = owned_booking(session, db.orm["Booking"], booking_id, lock=True)
        if booking.status != "cancelled":
            if booking.check_in <= hotel_today():
                raise InputError(409, "CANCELLATION_CLOSED", "Cancellation closes on the check-in date")
            booking.status, booking.cancelled_at = "cancelled", datetime.now(timezone.utc)
            append_event(session, db.orm["Outbox"], booking, "booking.cancelled")
        result = booking_json(booking)
    return jsonify(result)


def availability():
    body = body_fields("room_ids", "check_in", "check_out")
    raw_ids = body["room_ids"]
    if not isinstance(raw_ids, list) or not 1 <= len(raw_ids) <= 100:
        raise InputError(detail="Provide between 1 and 100 room IDs")
    ids = [resource_id(value, 400) for value in raw_ids]
    if len(set(ids)) != len(ids):
        raise InputError(detail="Room IDs must be unique")
    start, end = stay_dates(body["check_in"], body["check_out"], 422)
    db = current_app.extensions["data"]
    try:
        model = db.orm["Booking"]
        with db.session() as session:
            occupied = set(session.scalars(
                select(model.room_id).where(model.room_id.in_(ids), model.status == "confirmed",
                                            model.check_in < end, model.check_out > start)
            ))
    except SQLAlchemyError:
        raise unavailable() from None
    return jsonify(available_room_ids=[str(room_id) for room_id in ids if room_id not in occupied])


def review_eligibility(booking_id):
    booking_id = resource_id(booking_id)
    body = body_fields("user_id", "hotel_id")
    user_id = resource_id(body["user_id"], 400)
    hotel_id = resource_id(body["hotel_id"], 400)
    db = current_app.extensions["data"]
    model = db.orm["Booking"]
    with db.session() as session:
        room_id = session.scalar(select(model.room_id).where(
            model.id == booking_id, model.user_id == user_id,
            model.status == "confirmed", model.check_out <= hotel_today(),
        ))
    # Eligible bookings are already past the cancellation cutoff.
    if room_id is None:
        return jsonify(eligible=False)
    return jsonify(eligible=room_snapshot(room_id)["hotel_id"] == str(hotel_id))


OPERATIONS = (
    ("checkReviewEligibility", "POST", "/internal/v1/bookings/<booking_id>/review-eligibility",
     "review-service", review_eligibility),
    ("createBooking", "POST", BOOKING_PATH, "user", create_booking),
    ("listMyBookings", "GET", BOOKING_PATH, "user", list_bookings),
    ("getMyBooking", "GET", BOOKING_PATH + "/<booking_id>", "user", get_booking),
    ("cancelMyBooking", "PATCH", BOOKING_PATH + "/<booking_id>", "user", cancel_booking),
    ("checkRoomAvailability", "POST", "/internal/v1/availability/check", "hotel-service", availability),
)
