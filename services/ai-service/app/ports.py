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


class PlacesProviderError(Exception):
    """Base exception for Places provider failures."""


class PlacesProviderTimeoutError(PlacesProviderError):
    """Raised when the Places provider times out."""


class PlacesProviderRateLimitError(PlacesProviderError):
    """Raised when the Places provider rate-limits requests."""


class PlacesProviderUnavailableError(PlacesProviderError):
    """Raised when the Places provider is unavailable or unconfigured."""


class PlacesProviderResponseError(PlacesProviderError):
    """Raised when the Places provider returns malformed or invalid output."""


class GeminiAdapter(Protocol):
    def parse_recommendation(self, prompt: str, reference_date: str) -> dict: ...

    def parse_search_filters(self, prompt: str, reference_date: str) -> dict: ...


class PlacesProvider(Protocol):
    def search_nearby(
        self, lat: float, lon: float, radius_m: int, category: str | None = None
    ) -> list[dict]: ...


class PlacesExplainer(Protocol):
    def explain_places(
        self, candidates: list[dict], preference: str | None = None
    ) -> dict: ...


class HotelCatalogClient(Protocol):
    def get_hotel(self, hotel_id: str) -> dict: ...

    def list_hotels(self, filters: dict) -> list[dict]: ...

    def list_hotel_rooms(self, hotel_id: str, filters: dict) -> list[dict]: ...
