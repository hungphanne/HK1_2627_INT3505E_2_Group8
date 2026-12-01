from itertools import islice

from flask import current_app, jsonify
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from shared.internal import BIGINT_MAX, available_ids, unavailable
from shared.validation import InputError, page_response, pagination, query_args, query_int, resource_id, stay_dates

ROOM_FILTERS = ("check_in", "check_out", "guests", "min_price_vnd", "max_price_vnd", "page", "per_page")


def hotel_json(hotel):
    result = dict(id=str(hotel.id), name=hotel.name, city=hotel.city, address=hotel.address,
                  latitude=float(hotel.latitude), longitude=float(hotel.longitude))
    if hotel.description is not None:
        result["description"] = hotel.description
    return result


def room_json(room):
    return dict(id=str(room.id), hotel_id=str(room.hotel_id), name=room.name,
                capacity=room.capacity, price_per_night_vnd=room.price_per_night_vnd, active=room.active)


def filters(args, room, range_status):
    start, end = args.get("check_in"), args.get("check_out")
    dates = None
    if start is not None or end is not None:
        dates = stay_dates(start, end, range_status)
    guests = query_int(args, "guests")
    low = query_int(args, "min_price_vnd", minimum=0)
    high = query_int(args, "max_price_vnd", minimum=0)
    if low is not None and high is not None and low > high:
        raise InputError(range_status, "INVALID_PRICE_RANGE", "Minimum price exceeds maximum price")
    conditions = [room.active.is_(True)]
    if guests is not None:
        conditions.append(room.capacity >= min(guests, 21))
    if low is not None:
        conditions.append(room.price_per_night_vnd >= low if low <= BIGINT_MAX else False)
    if high is not None and high < BIGINT_MAX:
        conditions.append(room.price_per_night_vnd <= high)
    return conditions, dates


def check_availability(ids, dates):
    available = set()
    iterator = iter(ids)
    while batch := list(islice(iterator, 100)):
        available.update(available_ids(batch, *dates))
    return available


def list_hotels():
    args = query_args(*ROOM_FILTERS, "city", "sort")
    page, per_page = pagination(args, maximum=100)
    db = current_app.extensions["data"]
    hotel, room = db.orm["Hotel"], db.orm["Room"]
    conditions, dates = filters(args, room, 422)
    sort = args.get("sort", "name")
    orders = {"name": hotel.name.asc(), "-name": hotel.name.desc(),
              "city": hotel.city.asc(), "-city": hotel.city.desc()}
    if sort not in orders:
        raise InputError(detail="Unknown hotel sort")
    city = args.get("city")
    criteria = [hotel.active.is_(True)]
    if city is not None:
        if not city.strip() or "\x00" in city:
            raise InputError(detail="City must be nonempty")
        criteria.append(func.lower(hotel.city) == func.lower(city.strip()))
    with db.session() as session:
        if dates:
            candidates = session.execute(select(room.id, room.hotel_id).join(hotel, hotel.id == room.hotel_id)
                                         .where(*criteria, *conditions).order_by(room.id)).all()
            available = check_availability((row.id for row in candidates), dates)
            criteria.append(hotel.id.in_({row.hotel_id for row in candidates if row.id in available}))
        elif len(conditions) > 1:
            criteria.append(select(room.id).where(room.hotel_id == hotel.id, *conditions).exists())
        rows = session.scalars(select(hotel).where(*criteria).order_by(orders[sort], hotel.id)).all()
        return page_response(rows, page, per_page, hotel_json)


def get_hotel(hotel_id):
    db = current_app.extensions["data"]
    hotel_id = resource_id(hotel_id)
    with db.session() as session:
        hotel = session.get(db.orm["Hotel"], hotel_id)
        if hotel is None or not hotel.active:
            raise InputError(404, "NOT_FOUND", "Hotel not found")
        return jsonify(hotel_json(hotel))


def list_rooms(hotel_id):
    hotel_id = resource_id(hotel_id)
    args = query_args(*ROOM_FILTERS)
    page, per_page = pagination(args, maximum=100)
    db = current_app.extensions["data"]
    room = db.orm["Room"]
    conditions, dates = filters(args, room, 400)
    with db.session() as session:
        hotel = session.get(db.orm["Hotel"], hotel_id)
        if hotel is None or not hotel.active:
            raise InputError(404, "NOT_FOUND", "Hotel not found")
        rows = session.scalars(select(room).where(room.hotel_id == hotel_id, *conditions)
                               .order_by(room.price_per_night_vnd, room.id)).all()
        if dates:
            available = check_availability((row.id for row in rows), dates)
            rows = [row for row in rows if row.id in available]
        return page_response(rows, page, per_page, room_json)


def load_room(session, db, room_id):
    room, hotel = db.orm["Room"], db.orm["Hotel"]
    result = session.execute(select(room, hotel.active).join(hotel, hotel.id == room.hotel_id)
                             .where(room.id == room_id)).one_or_none()
    if result is None:
        raise InputError(404, "NOT_FOUND", "Room not found")
    return result


def get_room(room_id):
    db = current_app.extensions["data"]
    room_id = resource_id(room_id)
    with db.session() as session:
        room, hotel_active = load_room(session, db, room_id)
        if not room.active or not hotel_active:
            raise InputError(404, "NOT_FOUND", "Room not found")
        return jsonify(room_json(room))


def snapshot(room_id):
    db = current_app.extensions["data"]
    room_id = resource_id(room_id)
    try:
        with db.session() as session:
            room, hotel_active = load_room(session, db, room_id)
            return jsonify(room_id=str(room.id), hotel_id=str(room.hotel_id),
                           active=room.active and hotel_active, capacity=room.capacity,
                           price_per_night_vnd=room.price_per_night_vnd)
    except SQLAlchemyError:
        raise unavailable() from None


OPERATIONS = (
    ("listHotels", "GET", "/api/v1/hotels", None, list_hotels),
    ("getHotel", "GET", "/api/v1/hotels/<hotel_id>", None, get_hotel),
    ("listHotelRooms", "GET", "/api/v1/hotels/<hotel_id>/rooms", None, list_rooms),
    ("getRoom", "GET", "/api/v1/rooms/<room_id>", None, get_room),
    ("getRoomBookingSnapshot", "GET", "/internal/v1/rooms/<room_id>/booking-snapshot", "booking-service", snapshot),
)
