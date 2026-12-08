import json
import logging
import math

from shared.validation import InputError

from ..geo import format_distance_explanation, haversine_meters
from ..ports import (
    HotelCatalogClient,
    PlacesExplainer,
    PlacesProvider,
    PlacesProviderError,
    PlacesProviderResponseError,
)

logger = logging.getLogger(__name__)

VALID_CATEGORIES = ("food", "transport", "entertainment")
VALID_SOURCES = ("google", "osm", "seed")
MAX_EXPLANATION_LENGTH = 300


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


def _normalize_place(
    raw: dict,
    expected_source: str,
    is_fallback: bool,
    hotel_lat: float,
    hotel_lon: float,
    radius_m: int,
    requested_category: str | None = None,
) -> tuple[float, dict] | None:
    if not isinstance(raw, dict):
        raise PlacesProviderResponseError("Place entry must be a dict")
    raw_id = raw.get("provider_id")
    raw_name = raw.get("name")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise PlacesProviderResponseError("Place entry is missing a valid provider_id")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise PlacesProviderResponseError("Place entry is missing a valid name")

    category = raw.get("category")
    if category not in VALID_CATEGORIES:
        raise PlacesProviderResponseError(f"Invalid place category: {category!r}")
    if requested_category is not None and category != requested_category:
        return None

    lat = raw.get("latitude")
    lon = raw.get("longitude")
    if (
        isinstance(lat, bool)
        or isinstance(lon, bool)
        or not isinstance(lat, (int, float))
        or not isinstance(lon, (int, float))
    ):
        raise PlacesProviderResponseError("Invalid place coordinates")
    lat_f = float(lat)
    lon_f = float(lon)
    if (
        not math.isfinite(lat_f)
        or not math.isfinite(lon_f)
        or not (-90.0 <= lat_f <= 90.0)
        or not (-180.0 <= lon_f <= 180.0)
    ):
        raise PlacesProviderResponseError("Place coordinates are out of range")

    distance_m = haversine_meters(hotel_lat, hotel_lon, lat_f, lon_f)
    if distance_m > radius_m:
        return None

    address = raw.get("address")
    clean_address = address.strip() if isinstance(address, str) and address.strip() else None

    raw_explanation = raw.get("explanation")
    if isinstance(raw_explanation, str) and raw_explanation.strip():
        explanation = raw_explanation.strip()[:MAX_EXPLANATION_LENGTH]
    else:
        explanation = format_distance_explanation(distance_m, clean_address)

    place = {
        "provider_id": raw_id.strip(),
        "name": raw_name.strip(),
        "category": category,
        "latitude": lat_f,
        "longitude": lon_f,
        "source": expected_source,
        "is_fallback": is_fallback,
        "explanation": explanation,
    }
    if clean_address:
        place["address"] = clean_address
    return distance_m, place


def _normalize_and_rank_candidates(
    raw_places: list[dict],
    expected_source: str,
    is_fallback: bool,
    hotel_lat: float,
    hotel_lon: float,
    radius_m: int,
    requested_category: str | None = None,
    limit: int = 20,
) -> list[dict]:
    if not isinstance(raw_places, list):
        raise PlacesProviderResponseError("Places provider output must be a list")

    deduped: dict[str, tuple[float, dict]] = {}
    for item in raw_places:
        normalized = _normalize_place(
            item,
            expected_source=expected_source,
            is_fallback=is_fallback,
            hotel_lat=hotel_lat,
            hotel_lon=hotel_lon,
            radius_m=radius_m,
            requested_category=requested_category,
        )
        if normalized is None:
            continue
        distance_m, place = normalized
        pid = place["provider_id"]
        if pid not in deduped or distance_m < deduped[pid][0]:
            deduped[pid] = (distance_m, place)

    ordered = sorted(deduped.values(), key=lambda entry: (entry[0], entry[1]["provider_id"]))
    return [entry[1] for entry in ordered[:limit]]


def rank_and_explain_places(
    candidates: list[dict],
    explainer: PlacesExplainer | None = None,
    preference: str | None = None,
) -> list[dict]:
    """Apply optional AI ranking/explanation strictly bounded to provider candidates (FR-PLACE-04).

    Guarantees:
    - Output provider_ids are strictly a subset of provider candidates (hallucinated IDs dropped).
    - Provider-owned fields (provider_id, name, category, latitude, longitude, address, source,
      is_fallback) are immutable and can never be modified by an explainer.
    - If explainer errors or returns malformed/ungrounded output, deterministic provider ordering
      and distance-grounded explanations are preserved.
    """
    if not candidates or explainer is None:
        return [dict(item) for item in candidates]

    whitelist = {item["provider_id"]: dict(item) for item in candidates}
    candidates_snapshot = [dict(item) for item in candidates]

    try:
        suggestion = explainer.explain_places(candidates_snapshot, preference)
    except Exception as exc:
        logger.warning(
            json.dumps(
                {
                    "event": "places_explainer_failed",
                    "error_type": type(exc).__name__,
                }
            )
        )
        return [dict(item) for item in candidates]

    if not isinstance(suggestion, dict) or not isinstance(suggestion.get("items"), list):
        logger.warning(json.dumps({"event": "places_explainer_invalid_format"}))
        return [dict(item) for item in candidates]

    ranked: list[dict] = []
    seen: set[str] = set()
    dropped_unknown = 0

    for entry in suggestion["items"]:
        if not isinstance(entry, dict):
            continue
        pid = entry.get("provider_id")
        if not isinstance(pid, str) or pid not in whitelist:
            dropped_unknown += 1
            continue
        if pid in seen:
            continue
        seen.add(pid)

        # Always start from immutable provider record; never trust coordinates/name/address from LLM.
        grounded = dict(whitelist[pid])
        llm_explanation = entry.get("explanation")
        if isinstance(llm_explanation, str) and llm_explanation.strip():
            grounded["explanation"] = llm_explanation.strip()[:MAX_EXPLANATION_LENGTH]
        ranked.append(grounded)

    if dropped_unknown:
        logger.warning(
            json.dumps(
                {
                    "event": "places_explainer_dropped_unknown_ids",
                    "dropped_count": dropped_unknown,
                }
            )
        )

    if not ranked:
        logger.warning(json.dumps({"event": "places_explainer_no_valid_candidates"}))
        return [dict(item) for item in candidates]

    # Append remaining provider-backed candidates in deterministic distance order.
    for candidate in candidates:
        if candidate["provider_id"] not in seen:
            ranked.append(dict(candidate))
    return ranked


def get_nearby_places_for_hotel(
    hotel_id: str,
    hotel_client: HotelCatalogClient,
    places_provider: PlacesProvider,
    fallback_provider: PlacesProvider | None = None,
    category: str | None = None,
    radius_m: int = 1000,
    explainer: PlacesExplainer | None = None,
    limit: int = 20,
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

    final_source = provider_source
    final_is_fallback = is_fallback

    try:
        raw_places = places_provider.search_nearby(lat, lon, radius_m, category)
        candidates = _normalize_and_rank_candidates(
            raw_places=raw_places,
            expected_source=provider_source,
            is_fallback=is_fallback,
            hotel_lat=lat,
            hotel_lon=lon,
            radius_m=radius_m,
            requested_category=category,
            limit=limit,
        )
    except PlacesProviderError as exc:
        if fallback_provider is None or places_provider is fallback_provider:
            raise
        logger.warning(
            json.dumps(
                {
                    "event": "places_provider_fallback",
                    "hotel_id": hotel_id,
                    "primary_source": provider_source,
                    "fallback_source": "seed",
                    "error_type": type(exc).__name__,
                }
            )
        )
        raw_places = fallback_provider.search_nearby(lat, lon, radius_m, category)
        final_source = "seed"
        final_is_fallback = True
        candidates = _normalize_and_rank_candidates(
            raw_places=raw_places,
            expected_source=final_source,
            is_fallback=final_is_fallback,
            hotel_lat=lat,
            hotel_lon=lon,
            radius_m=radius_m,
            requested_category=category,
            limit=limit,
        )

    ranked = rank_and_explain_places(
        candidates=candidates,
        explainer=explainer,
        preference=category,
    )
    logger.info(
        json.dumps(
            {
                "event": "nearby_places_resolved",
                "hotel_id": hotel_id,
                "source": final_source,
                "is_fallback": final_is_fallback,
                "category": category,
                "radius_m": radius_m,
                "count": len(ranked),
            }
        )
    )
    return {
        "data": ranked,
        "source": final_source,
        "is_fallback": final_is_fallback,
    }
