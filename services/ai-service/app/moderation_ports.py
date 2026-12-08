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


class ModerationGeminiAdapter(Protocol):
    def moderate_review(self, content: str, rating: int) -> dict: ...
