import os

from flask import current_app, jsonify

from shared.http import problem
from shared.validation import InputError, body_fields

from ..adapters import FakeGeminiAdapter, LiveGeminiAdapter
from ..clients import HttpHotelClient
from ..ports import (
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
    DependencyUnavailableError,
)
from ..services import search_rooms_natural_language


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
        timeout = float(
            current_app.config.get("AI_REQUEST_TIMEOUT_SECONDS")
            or os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "10")
        )
        return LiveGeminiAdapter(api_key=api_key, model=model, timeout_seconds=timeout)
    raise AIProviderUnavailableError(f"Unsupported AI_PROVIDER: {provider}")


def _get_hotel_client():
    injected = current_app.extensions.get("hotel_client")
    if injected is not None:
        return injected
    return HttpHotelClient()


def search_hotels_natural_language():
    body = body_fields("prompt")
    prompt = body["prompt"]
    if not isinstance(prompt, str) or not prompt.strip():
        raise InputError(400, "INVALID_REQUEST", "prompt must be a non-empty string")
    if len(prompt) > 1000:
        raise InputError(422, "VALIDATION_ERROR", "prompt must not exceed 1000 characters")

    try:
        result = search_rooms_natural_language(
            prompt=prompt.strip(),
            gemini_adapter=_get_gemini_adapter(),
            hotel_client=_get_hotel_client(),
        )
    except AIProviderRateLimitError as exc:
        current_app.logger.warning("ai_provider_rate_limited: %s", exc)
        response = problem(429, "AI_RATE_LIMITED", "Too many AI search requests; please retry later")
        response.headers["Retry-After"] = "5"
        return response
    except AIProviderTimeoutError as exc:
        current_app.logger.warning("ai_provider_timeout: %s", exc)
        return problem(504, "AI_PROVIDER_TIMEOUT", "AI provider timed out")
    except AIProviderUnavailableError as exc:
        current_app.logger.warning("ai_provider_unavailable: %s", exc)
        return problem(503, "AI_PROVIDER_UNAVAILABLE", "AI provider is temporarily unavailable")
    except AIProviderResponseError as exc:
        current_app.logger.warning("ai_provider_response_error: %s", exc)
        return problem(502, "AI_PROVIDER_ERROR", "AI provider returned an invalid response")
    except DependencyUnavailableError as exc:
        current_app.logger.warning("dependency_unavailable: %s", exc)
        return problem(503, "DEPENDENCY_UNAVAILABLE", "Hotel service is unavailable")

    return jsonify(result)


OPERATIONS = (
    ("searchHotelsNaturalLanguage", "POST", "/api/v1/ai/searches", None, search_hotels_natural_language),
    ("getNearbyPlaces", "GET", "/api/v1/hotels/<hotel_id>/nearby-places", None),
)
