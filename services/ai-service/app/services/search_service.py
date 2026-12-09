from datetime import date, datetime
import re
from uuid import UUID
from zoneinfo import ZoneInfo

from ..ports import (
    AIProviderResponseError,
    DependencyUnavailableError,
    GeminiAdapter,
    HotelCatalogClient,
)

FILTER_KEYS = ("city", "check_in", "check_out", "guests", "min_price_vnd", "max_price_vnd")
CLARIFICATION_ORDER = ("city", "check_in", "check_out", "guests")
ROOM_KEYS = ("id", "hotel_id", "name", "capacity", "price_per_night_vnd", "active")
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


def _is_int(value) -> bool:
    return type(value) is int


def _is_number(value) -> bool:
    return type(value) in (int, float)


def _require_uuid_str(value, field_name: str) -> str:
    if not isinstance(value, str) or not UUID_RE.fullmatch(value):
        raise DependencyUnavailableError(f"Invalid UUID for {field_name}")
    try:
        UUID(value)
    except ValueError as exc:
        raise DependencyUnavailableError(f"Invalid UUID for {field_name}") from exc
    return value


def validate_hotel_item(hotel) -> dict:
    if not isinstance(hotel, dict):
        raise DependencyUnavailableError("Hotel item must be a JSON object")
    _require_uuid_str(hotel.get("id"), "hotel.id")
    name = hotel.get("name")
    city = hotel.get("city")
    address = hotel.get("address")
    latitude = hotel.get("latitude")
    longitude = hotel.get("longitude")
    if not isinstance(name, str) or not name.strip():
        raise DependencyUnavailableError("Invalid hotel.name")
    if not isinstance(city, str) or not city.strip():
        raise DependencyUnavailableError("Invalid hotel.city")
    if not isinstance(address, str) or not address.strip():
        raise DependencyUnavailableError("Invalid hotel.address")
    if not _is_number(latitude) or not -90 <= latitude <= 90:
        raise DependencyUnavailableError("Invalid hotel.latitude")
    if not _is_number(longitude) or not -180 <= longitude <= 180:
        raise DependencyUnavailableError("Invalid hotel.longitude")
    return hotel


def validate_room_item(room) -> dict:
    if not isinstance(room, dict):
        raise DependencyUnavailableError("Room item must be a JSON object")
    room_id = _require_uuid_str(room.get("id"), "room.id")
    hotel_id = _require_uuid_str(room.get("hotel_id"), "room.hotel_id")
    name = room.get("name")
    capacity = room.get("capacity")
    price = room.get("price_per_night_vnd")
    active = room.get("active")
    if not isinstance(name, str) or not name.strip():
        raise DependencyUnavailableError("Invalid room.name")
    if not _is_int(capacity) or capacity < 1:
        raise DependencyUnavailableError("Invalid room.capacity")
    if not _is_int(price) or price < 0:
        raise DependencyUnavailableError("Invalid room.price_per_night_vnd")
    if type(active) is not bool:
        raise DependencyUnavailableError("Invalid room.active")
    return {
        "id": room_id,
        "hotel_id": hotel_id,
        "name": name,
        "capacity": capacity,
        "price_per_night_vnd": price,
        "active": active,
    }


def _parse_iso_date(value) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise AIProviderResponseError("Invalid date format in AI filters")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise AIProviderResponseError("Invalid calendar date in AI filters") from exc


def validate_and_normalize_filters(raw_filters: dict) -> dict:
    if not isinstance(raw_filters, dict):
        raise AIProviderResponseError("AI output must be a JSON object")
    unknown_keys = set(raw_filters.keys()) - set(FILTER_KEYS)
    if unknown_keys or not raw_filters:
        raise AIProviderResponseError(f"AI output contains unexpected or empty keys: {sorted(unknown_keys)}")
    normalized_input = {key: raw_filters.get(key) for key in FILTER_KEYS}

    city = normalized_input["city"]
    if city is not None:
        if not isinstance(city, str) or not city.strip():
            raise AIProviderResponseError("Invalid city in AI filters")
        city = city.strip()

    raw_check_in = normalized_input["check_in"]
    raw_check_out = normalized_input["check_out"]
    check_in_date = _parse_iso_date(raw_check_in) if raw_check_in is not None else None
    check_out_date = _parse_iso_date(raw_check_out) if raw_check_out is not None else None
    if check_in_date and check_out_date and check_out_date <= check_in_date:
        raise AIProviderResponseError("check_out must be after check_in")

    guests = normalized_input["guests"]
    if guests is not None and (not _is_int(guests) or guests < 1):
        raise AIProviderResponseError("guests must be an integer >= 1")

    min_price = normalized_input["min_price_vnd"]
    if min_price is not None and (not _is_int(min_price) or min_price < 0):
        raise AIProviderResponseError("min_price_vnd must be a non-negative integer")

    max_price = normalized_input["max_price_vnd"]
    if max_price is not None and (not _is_int(max_price) or max_price < 0):
        raise AIProviderResponseError("max_price_vnd must be a non-negative integer")

    if min_price is not None and max_price is not None and min_price > max_price:
        raise AIProviderResponseError("min_price_vnd cannot exceed max_price_vnd")

    return {
        "city": city,
        "check_in": check_in_date.isoformat() if check_in_date else None,
        "check_out": check_out_date.isoformat() if check_out_date else None,
        "guests": guests,
        "min_price_vnd": min_price,
        "max_price_vnd": max_price,
    }


def _missing_clarification_fields(filters: dict) -> list[str]:
    return [field for field in CLARIFICATION_ORDER if filters.get(field) is None]


def _serialize_room(room: dict) -> dict:
    return {key: room[key] for key in ROOM_KEYS}


def search_rooms_natural_language(
    prompt: str,
    gemini_adapter: GeminiAdapter,
    hotel_client: HotelCatalogClient,
    reference_date: str | None = None,
) -> dict:
    ref_date = reference_date or datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat()
    raw_filters = gemini_adapter.parse_search_filters(prompt, ref_date)
    filters = validate_and_normalize_filters(raw_filters)

    clarification_fields = _missing_clarification_fields(filters)
    if clarification_fields:
        return {
            "filters": filters,
            "rooms": [],
            "needs_clarification": True,
            "clarification_fields": clarification_fields,
            "availability_verified": False,
        }

    hotels = hotel_client.list_hotels(filters)
    if not isinstance(hotels, list):
        raise DependencyUnavailableError("Hotel list must be a JSON array")
    rooms = []
    for raw_hotel in hotels:
        hotel = validate_hotel_item(raw_hotel)
        raw_rooms = hotel_client.list_hotel_rooms(hotel["id"], filters)
        if not isinstance(raw_rooms, list):
            raise DependencyUnavailableError("Room list must be a JSON array")
        for raw_room in raw_rooms:
            room = validate_room_item(raw_room)
            if UUID(room["hotel_id"]) != UUID(hotel["id"]):
                raise DependencyUnavailableError("Room belongs to a different hotel")
            rooms.append(room)

    return {
        "filters": filters,
        "rooms": rooms,
        "needs_clarification": False,
        "clarification_fields": [],
        "availability_verified": True,
    }
