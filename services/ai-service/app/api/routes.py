import json
import os
from time import monotonic

from flask import current_app, jsonify

from shared.http import problem
from shared.validation import InputError, body_fields, query_args, query_int, resource_id

from ..adapters import (
    FakeGeminiAdapter,
    LiveGeminiAdapter,
    FakePlacesExplainer,
    LivePlacesExplainer,
    OsmPlacesProvider,
    SeedPlacesProvider,
)
from ..clients import HttpHotelClient
from ..adapters.places_snapshot import OsmSnapshotPlacesProvider, snapshot_provider
from ..geo import validate_timeout_seconds
from ..ports import (
    AIProviderError,
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    DependencyUnavailableError,
    AIProviderUnavailableError,
    PlacesProviderError,
    PlacesProviderRateLimitError,
    PlacesProviderUnavailableError,
)
from ..services.recommendation_service import recommend
from ..services import get_nearby_places_for_hotel, search_rooms_natural_language

SEARCH_DEADLINE_SECONDS = 13.0
MAX_GEMINI_SEARCH_BUDGET_SECONDS = 10.0


def _get_gemini_adapter():
    injected = current_app.extensions.get("gemini_adapter")
    if injected is not None:
        return injected

    provider = str(current_app.config.get("AI_PROVIDER") or os.getenv("AI_PROVIDER", "fake")).strip().lower()
    if provider == "fake":
        return FakeGeminiAdapter()
    if provider == "gemini":
        api_key = current_app.config.get("GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY", "")
        model = current_app.config.get("GEMINI_MODEL") or os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
        raw_timeout = current_app.config.get(
            "AI_REQUEST_TIMEOUT_SECONDS", os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "10")
        )
        timeout = validate_timeout_seconds(
            raw_timeout, name="AI_REQUEST_TIMEOUT_SECONDS", error_cls=AIProviderUnavailableError,
        )
        search_settings = {
            name: validate_timeout_seconds(
                current_app.config.get(name, os.getenv(name, default)),
                name=name, error_cls=AIProviderUnavailableError,
            )
            for name, default in (
                ("AI_SEARCH_ATTEMPT_TIMEOUT_SECONDS", "5.5"),
                ("AI_SEARCH_RETRY_BUDGET_SECONDS", "9"),
            )
        }
        budget = search_settings["AI_SEARCH_RETRY_BUDGET_SECONDS"]
        if budget > MAX_GEMINI_SEARCH_BUDGET_SECONDS:
            raise AIProviderUnavailableError("AI Search retry budget exceeds 10 seconds")
        return LiveGeminiAdapter(
            api_key=api_key, model=model, budget_seconds=budget,
            timeout_seconds=min(timeout, search_settings["AI_SEARCH_ATTEMPT_TIMEOUT_SECONDS"]),
        )
    raise AIProviderUnavailableError(f"Unsupported AI_PROVIDER: {provider}")


def _get_hotel_client(*, deadline=None, paginate=False):
    injected = current_app.extensions.get("hotel_client")
    if injected is not None:
        return injected
    return HttpHotelClient(deadline=deadline, paginate=paginate)


def _get_seed_places_provider():
    seed_path = current_app.config.get("PLACES_SEED_PATH") or os.getenv("PLACES_SEED_PATH", "")
    return SeedPlacesProvider(seed_path=seed_path or None)


def _get_places_provider(fallback):
    injected = current_app.extensions.get("places_provider")
    if injected is not None:
        return injected

    provider = str(current_app.config.get("PLACES_PROVIDER") or os.getenv("PLACES_PROVIDER", "seed")).strip().lower()
    raw_timeout = (
        current_app.config["PLACES_TIMEOUT_SECONDS"]
        if "PLACES_TIMEOUT_SECONDS" in current_app.config
        else os.getenv("PLACES_TIMEOUT_SECONDS", "5")
    )
    timeout = validate_timeout_seconds(
        raw_timeout,
        name="PLACES_TIMEOUT_SECONDS",
        error_cls=PlacesProviderUnavailableError,
    )

    if provider == "seed":
        return fallback if fallback is not None else _get_seed_places_provider()
    if provider == "osm":
        return OsmPlacesProvider(timeout_seconds=timeout)
    if provider == "osm_snapshot":
        return snapshot_provider()
    if provider == "google":
        raise PlacesProviderUnavailableError("Google Places provider is not configured")
    raise PlacesProviderUnavailableError(f"Unsupported PLACES_PROVIDER: {provider}")


def _get_places_explainer():
    if "places_explainer" in current_app.extensions:
        return current_app.extensions["places_explainer"]

    provider = str(current_app.config.get("AI_PROVIDER") or os.getenv("AI_PROVIDER", "fake")).strip().lower()
    if provider == "fake":
        return FakePlacesExplainer()
    if provider == "gemini":
        api_key = str(current_app.config.get("GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY", "")).strip()
        model = str(
            current_app.config.get("GEMINI_MODEL") or os.getenv("GEMINI_MODEL", "gemini-3.5-flash")
        ).strip()
        raw_timeout = (
            current_app.config["AI_REQUEST_TIMEOUT_SECONDS"]
            if "AI_REQUEST_TIMEOUT_SECONDS" in current_app.config
            else os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "10")
        )
        try:
            if not api_key:
                raise AIProviderUnavailableError("GEMINI_API_KEY is not configured")
            timeout = validate_timeout_seconds(
                raw_timeout,
                name="AI_REQUEST_TIMEOUT_SECONDS",
                error_cls=AIProviderUnavailableError,
            )
            return LivePlacesExplainer(api_key=api_key, model=model, timeout_seconds=timeout)
        except AIProviderError as exc:
            current_app.logger.warning(
                json.dumps(
                    {
                        "event": "places_explainer_init_fallback",
                        "error_type": type(exc).__name__,
                    }
                )
            )
            return FakePlacesExplainer()

    current_app.logger.warning(
        json.dumps(
            {
                "event": "places_explainer_init_fallback",
                "error_type": "UnsupportedAIProvider",
            }
        )
    )
    return FakePlacesExplainer()


def get_nearby_places(hotel_id):
    hotel_uuid = str(resource_id(hotel_id))
    args = query_args("category", "radius_m")
    category = args.get("category")
    radius_m = query_int(args, "radius_m", minimum=100, maximum=5000, default=1000)

    if "places_fallback_provider" in current_app.extensions:
        fallback = current_app.extensions["places_fallback_provider"]
    else:
        fallback = _get_seed_places_provider()
    explainer = _get_places_explainer()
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

    response = jsonify(result)
    if result["source"] == "osm":
        response.headers["X-HotelGenie-Places-Origin"] = (
            "osm_snapshot" if isinstance(primary, OsmSnapshotPlacesProvider) else "osm_live"
        )
    return response


def search_hotels_natural_language():
    return _natural_language(False)


def recommend_hotels():
    return _natural_language(True)


def _natural_language(recommendation):
    deadline = monotonic() + SEARCH_DEADLINE_SECONDS
    body = body_fields("prompt")
    prompt = body["prompt"]
    if not isinstance(prompt, str) or not prompt.strip():
        raise InputError(400, "INVALID_REQUEST", "prompt must be a non-empty string")
    if len(prompt) > 1000:
        raise InputError(422, "VALIDATION_ERROR", "prompt must not exceed 1000 characters")

    try:
        adapter = _get_gemini_adapter()
        live_deadline = deadline if isinstance(adapter, LiveGeminiAdapter) else None
        client = _get_hotel_client(deadline=live_deadline, paginate=recommendation)
        if recommendation:
            result = recommend(prompt.strip(), adapter, client, live_deadline)
        else:
            result = search_rooms_natural_language(prompt.strip(), adapter, client)
    except AIProviderRateLimitError:
        current_app.logger.warning("ai_provider_rate_limited")
        response = problem(429, "AI_RATE_LIMITED", "Too many AI search requests; please retry later")
        response.headers["Retry-After"] = "5"
        return response
    except AIProviderTimeoutError:
        current_app.logger.warning("ai_provider_timeout")
        return problem(504, "AI_PROVIDER_TIMEOUT", "AI provider timed out")
    except AIProviderUnavailableError:
        current_app.logger.warning("ai_provider_unavailable")
        return problem(503, "AI_PROVIDER_UNAVAILABLE", "AI provider is temporarily unavailable")
    except AIProviderResponseError:
        current_app.logger.warning("ai_provider_response_error")
        return problem(502, "AI_PROVIDER_ERROR", "AI provider returned an invalid response")
    except DependencyUnavailableError as exc:
        current_app.logger.warning("dependency_unavailable: %s", exc)
        return problem(503, "DEPENDENCY_UNAVAILABLE",
                       "Recommendation dependency unavailable" if recommendation else "Hotel service is unavailable")

    return jsonify(result)


OPERATIONS = (
    ("recommendHotels", "POST", "/api/v1/ai/recommendations", None, recommend_hotels),
    ("searchHotelsNaturalLanguage", "POST", "/api/v1/ai/searches", None, search_hotels_natural_language),
    ("getNearbyPlaces", "GET", "/api/v1/hotels/<hotel_id>/nearby-places", None, get_nearby_places),
)
