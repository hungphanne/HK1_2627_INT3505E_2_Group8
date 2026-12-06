import logging
import math

from shared.validation import InputError

from ..ports import HotelCatalogClient, PlacesProvider, PlacesProviderError

logger = logging.getLogger(__name__)

VALID_CATEGORIES = ("food", "transport", "entertainment")
VALID_SOURCES = ("google", "osm", "seed")


def _validate_coordinates(hotel: dict) -> tuple[float, float]:
    lat = hotel.get("latitude")
    lon = hotel.get("longitude")
    if (
        isinstance(lat, bool)
        or isinstance(lon, bool)
        or not isinstance(lat, (int, float))
        or not isinstance(lon, (int, float))
    ):
        raise InputError(400, "INVALID_REQUEST", "Hotel coordinates are missing or invalid")
    lat_f = float(lat)
    lon_f = float(lon)
    if (
        not math.isfinite(lat_f)
        or not math.isfinite(lon_f)
        or not (-90.0 <= lat_f <= 90.0)
        or not (-180.0 <= lon_f <= 180.0)
    ):
        raise InputError(400, "INVALID_REQUEST", "Hotel coordinates are out of range")
    return lat_f, lon_f


def _normalize_place(raw: dict, expected_source: str, is_fallback: bool) -> dict:
    if not isinstance(raw, dict):
        raise PlacesProviderError("Place entry must be a dict")
    category = raw.get("category")
    if category not in VALID_CATEGORIES:
        raise PlacesProviderError(f"Invalid place category: {category!r}")
    lat = raw.get("latitude")
    lon = raw.get("longitude")
    if (
        isinstance(lat, bool)
        or isinstance(lon, bool)
        or not isinstance(lat, (int, float))
        or not isinstance(lon, (int, float))
    ):
        raise PlacesProviderError("Invalid place coordinates")

    place = {
        "provider_id": str(raw["provider_id"]),
        "name": str(raw["name"]),
        "category": category,
        "latitude": float(lat),
        "longitude": float(lon),
        "source": expected_source,
        "is_fallback": is_fallback,
    }
    if isinstance(raw.get("address"), str) and raw["address"].strip():
        place["address"] = raw["address"].strip()
    if isinstance(raw.get("explanation"), str) and raw["explanation"].strip():
        place["explanation"] = raw["explanation"].strip()
    return place


def get_nearby_places_for_hotel(
    hotel_id: str,
    hotel_client: HotelCatalogClient,
    places_provider: PlacesProvider,
    fallback_provider: PlacesProvider | None = None,
    category: str | None = None,
    radius_m: int = 1000,
) -> dict:
    """Fetch hotel coordinates from Hotel Service and return nearby places."""
    if category is not None and category not in VALID_CATEGORIES:
        raise InputError(
            400,
            "INVALID_REQUEST",
            "category must be one of: food, transport, entertainment",
        )
    if not isinstance(radius_m, int) or isinstance(radius_m, bool) or not (100 <= radius_m <= 5000):
        raise InputError(400, "INVALID_REQUEST", "radius_m must be between 100 and 5000")

    hotel = hotel_client.get_hotel(hotel_id)
    lat, lon = _validate_coordinates(hotel)

    provider_source = getattr(places_provider, "source", "seed")
    if provider_source not in VALID_SOURCES:
        provider_source = "seed"
    is_fallback = bool(getattr(places_provider, "is_fallback", provider_source == "seed"))

    try:
        raw_places = places_provider.search_nearby(lat, lon, radius_m, category)
        normalized = [_normalize_place(item, provider_source, is_fallback) for item in raw_places]
        return {
            "data": normalized,
            "source": provider_source,
            "is_fallback": is_fallback,
        }
    except PlacesProviderError as exc:
        if fallback_provider is None or places_provider is fallback_provider:
            raise
        logger.warning(
            "places_provider_fallback hotel_id=%s primary_source=%s error=%s",
            hotel_id,
            provider_source,
            exc,
        )
        raw_places = fallback_provider.search_nearby(lat, lon, radius_m, category)
        normalized = [_normalize_place(item, "seed", True) for item in raw_places]
        return {
            "data": normalized,
            "source": "seed",
            "is_fallback": True,
        }
