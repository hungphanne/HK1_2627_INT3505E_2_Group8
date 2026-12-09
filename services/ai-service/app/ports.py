from typing import Protocol


class AIProviderError(Exception):
    """Base exception for AI provider failures."""


class AIProviderTimeoutError(AIProviderError):
    """Raised when the AI provider times out."""


class AIProviderRateLimitError(AIProviderError):
    """Raised when the AI provider rate-limits requests."""


class AIProviderUnavailableError(AIProviderError):
    """Raised when the AI provider is unavailable or not configured."""


class AIProviderResponseError(AIProviderError):
    """Raised when the AI provider returns malformed or invalid output."""


class DependencyUnavailableError(Exception):
    """Raised when an upstream service is unavailable or returns invalid data."""


class GeminiAdapter(Protocol):
    def parse_search_filters(self, prompt: str, reference_date: str) -> dict: ...


class HotelCatalogClient(Protocol):
    def list_hotels(self, filters: dict) -> list[dict]: ...

    def list_hotel_rooms(self, hotel_id: str, filters: dict) -> list[dict]: ...
