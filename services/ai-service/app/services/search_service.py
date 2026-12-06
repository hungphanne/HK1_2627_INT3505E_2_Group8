from datetime import date, datetime
import re
from zoneinfo import ZoneInfo

from ..ports import AIProviderResponseError, GeminiAdapter, HotelCatalogClient

FILTER_KEYS = ("city", "check_in", "check_out", "guests", "min_price_vnd", "max_price_vnd")
CLARIFICATION_ORDER = ("city", "check_in", "check_out", "guests")
ROOM_KEYS = ("id", "hotel_id", "name", "capacity", "price_per_night_vnd", "active")


def _is_int(value) -> bool:
    return type(value) is int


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
    rooms = []
    for hotel in hotels:
        hotel_id = hotel.get("id")
        if not hotel_id:
            continue
        for room in hotel_client.list_hotel_rooms(str(hotel_id), filters):
            if all(key in room for key in ROOM_KEYS):
                rooms.append(_serialize_room(room))

    return {
        "filters": filters,
        "rooms": rooms,
        "needs_clarification": False,
        "clarification_fields": [],
        "availability_verified": True,
    }
