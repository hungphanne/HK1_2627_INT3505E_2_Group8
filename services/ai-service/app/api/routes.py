import json
import os

from flask import current_app, jsonify

from shared.http import problem
from shared.validation import query_args, query_int, resource_id

from ..adapters import OsmPlacesProvider, SeedPlacesProvider
from ..clients import HttpHotelClient
from ..ports import (
    PlacesProviderError,
    PlacesProviderRateLimitError,
    PlacesProviderUnavailableError,
)
from ..services import get_nearby_places_for_hotel


def _get_hotel_client():
    injected = current_app.extensions.get("hotel_client")
    if injected is not None:
        return injected
    return HttpHotelClient()


def _get_seed_places_provider():
    seed_path = current_app.config.get("PLACES_SEED_PATH") or os.getenv("PLACES_SEED_PATH", "")
    return SeedPlacesProvider(seed_path=seed_path or None)


def _get_places_provider(fallback):
    injected = current_app.extensions.get("places_provider")
    if injected is not None:
        return injected

    provider = str(current_app.config.get("PLACES_PROVIDER") or os.getenv("PLACES_PROVIDER", "seed")).strip().lower()
    raw_timeout = current_app.config.get("PLACES_TIMEOUT_SECONDS") or os.getenv("PLACES_TIMEOUT_SECONDS", "5")
    try:
        timeout = float(raw_timeout)
    except (TypeError, ValueError):
        raise PlacesProviderUnavailableError("PLACES_TIMEOUT_SECONDS must be a positive number") from None
    if timeout <= 0:
        raise PlacesProviderUnavailableError("PLACES_TIMEOUT_SECONDS must be positive")

    if provider == "seed":
        return fallback if fallback is not None else _get_seed_places_provider()
    if provider == "osm":
        return OsmPlacesProvider(timeout_seconds=timeout)
    if provider == "google":
        raise PlacesProviderUnavailableError("Google Places provider is not configured")
    raise PlacesProviderUnavailableError(f"Unsupported PLACES_PROVIDER: {provider}")


def get_nearby_places(hotel_id):
    hotel_uuid = str(resource_id(hotel_id))
    args = query_args("category", "radius_m")
    category = args.get("category")
    radius_m = query_int(args, "radius_m", minimum=100, maximum=5000, default=1000)

    if "places_fallback_provider" in current_app.extensions:
        fallback = current_app.extensions["places_fallback_provider"]
    else:
        fallback = _get_seed_places_provider()
    explainer = current_app.extensions.get("places_explainer")
    try:
        try:
            primary = _get_places_provider(fallback)
        except PlacesProviderError as exc:
            if fallback is None:
                raise
            current_app.logger.warning(
                json.dumps(
                    {
                        "event": "places_provider_init_fallback",
                        "error_type": type(exc).__name__,
                    }
                )
            )
            primary = fallback

        result = get_nearby_places_for_hotel(
            hotel_id=hotel_uuid,
            hotel_client=_get_hotel_client(),
            places_provider=primary,
            fallback_provider=fallback,
            category=category,
            radius_m=radius_m,
            explainer=explainer,
        )
    except PlacesProviderRateLimitError as exc:
        current_app.logger.warning(
            json.dumps({"event": "places_provider_rate_limited", "error_type": type(exc).__name__})
        )
        response = problem(429, "AI_RATE_LIMITED", "Too many places requests; please retry later")
        response.headers["Retry-After"] = "5"
        return response
    except PlacesProviderError as exc:
        current_app.logger.warning(
            json.dumps({"event": "places_provider_unavailable", "error_type": type(exc).__name__})
        )
        return problem(503, "DEPENDENCY_UNAVAILABLE", "Places provider is unavailable")

    return jsonify(result)


OPERATIONS = (
    ("searchHotelsNaturalLanguage", "POST", "/api/v1/ai/searches", None),
    ("getNearbyPlaces", "GET", "/api/v1/hotels/<hotel_id>/nearby-places", None, get_nearby_places),
)
