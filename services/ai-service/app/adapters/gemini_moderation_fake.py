import re

from ..moderation_ports import (
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)

_REJECTED_PATTERNS = re.compile(
    r"\b(?:lừa đảo|lua dao|scam|đồ khốn|chết tiệt|ngu ngốc|khiêu dâm|sex|xxx)\b",
    re.IGNORECASE,
)
_FLAGGED_PATTERNS = re.compile(
    r"(?:https?://|www\.|\bzalo\b|\bquảng cáo\b|\bkhuyến mãi\b|\b0\d{8,10}\b|[\w.+-]+@[\w-]+\.[\w.-]+)",
    re.IGNORECASE,
)
_NEGATIVE_PATTERNS = re.compile(
    r"\b(?:ồn|bẩn|dơ|tệ|kém|chậm|hỏng|không hài lòng|thất vọng|cũ|nhỏ|đắt)\b",
    re.IGNORECASE,
)
_POSITIVE_PATTERNS = re.compile(
    r"(?<!không\s)\b(?:sạch|tốt|tuyệt|tuyệt vời|nhiệt tình|hài lòng|đẹp|gần|tiện|thoải mái|thân thiện)\b",
    re.IGNORECASE,
)


class FakeModerationGeminiAdapter:
    """Deterministic fake Gemini adapter for review moderation tests and offline CI."""

    def __init__(self, simulate_error: str | None = None):
        self.simulate_error = simulate_error

    def _raise_if_simulated_error(self) -> None:
        if self.simulate_error == "timeout":
            raise AIProviderTimeoutError("Simulated Gemini timeout")
        if self.simulate_error == "rate_limit":
            raise AIProviderRateLimitError("Simulated Gemini rate limit")
        if self.simulate_error == "unavailable":
            raise AIProviderUnavailableError("Simulated Gemini unavailable")
        if self.simulate_error == "bad_response":
            raise AIProviderResponseError("Simulated malformed Gemini output")

    def moderate_review(self, content: str, rating: int) -> dict:
        self._raise_if_simulated_error()
        text = (content or "").strip()

        if _REJECTED_PATTERNS.search(text):
            return {
                "sentiment": "negative",
                "moderation_status": "rejected",
                "reason": "Nội dung chứa ngôn từ xúc phạm hoặc dấu hiệu lừa đảo vi phạm chính sách.",
            }

        if _FLAGGED_PATTERNS.search(text):
            return {
                "sentiment": "neutral",
                "moderation_status": "flagged",
                "reason": "Nội dung có dấu hiệu quảng cáo, liên kết hoặc thông tin liên hệ cần kiểm tra.",
            }

        has_negative = bool(_NEGATIVE_PATTERNS.search(text))
        has_positive = bool(_POSITIVE_PATTERNS.search(text))

        if has_negative and not has_positive:
            sentiment = "negative"
            reason = "Đánh giá trải nghiệm tiêu cực, không có nội dung vi phạm."
        elif has_positive and not has_negative:
            sentiment = "positive"
            reason = "Đánh giá tích cực, nội dung hợp lệ."
        elif rating <= 2 and not has_positive:
            sentiment = "negative"
            reason = "Đánh giá trải nghiệm tiêu cực, không có nội dung vi phạm."
        elif rating >= 4 and not has_negative:
            sentiment = "positive"
            reason = "Đánh giá tích cực, nội dung hợp lệ."
        else:
            sentiment = "neutral"
            reason = "Đánh giá trung tính, nội dung hợp lệ."

        return {
            "sentiment": sentiment,
            "moderation_status": "approved",
            "reason": reason,
        }
