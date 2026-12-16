from datetime import date, timedelta
import re

from ..ports import (
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)

CITY_PATTERNS = (
    (re.compile(r"\b(?:hà nội|ha noi)\b", re.IGNORECASE), "Hà Nội"),
    (re.compile(r"\b(?:đà nẵng|da nang)\b", re.IGNORECASE), "Đà Nẵng"),
    (re.compile(r"\b(?:hồ chí minh|ho chi minh|tp\.?\s*hcm|sài gòn|sai gon)\b", re.IGNORECASE), "Hồ Chí Minh"),
)


def _resolve_day_month(day: int, month: int, ref: date) -> date | None:
    try:
        candidate = date(ref.year, month, day)
    except ValueError:
        return None
    if candidate < ref:
        try:
            candidate = date(ref.year + 1, month, day)
        except ValueError:
            return None
    return candidate


def _parse_number_token(raw_num: str, unit: str | None) -> int:
    normalized = raw_num.replace(".", "").replace(",", ".")
    value = float(normalized)
    unit_lower = (unit or "").strip().lower()
    if unit_lower in {"triệu", "trieu", "tr"}:
        return int(round(value * 1_000_000))
    if unit_lower in {"k", "nghìn", "nghin"}:
        return int(round(value * 1_000))
    return int(round(value))


def _extract_dates(prompt: str, ref: date) -> tuple[str | None, str | None]:
    range_match = re.search(
        r"từ\s+(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s+đến\s+(\d{1,2})/(\d{1,2})(?:/(\d{4}))?",
        prompt,
        re.IGNORECASE,
    )
    if range_match:
        d1, m1, y1, d2, m2, y2 = range_match.groups()
        start = date(int(y1), int(m1), int(d1)) if y1 else _resolve_day_month(int(d1), int(m1), ref)
        end = date(int(y2), int(m2), int(d2)) if y2 else _resolve_day_month(int(d2), int(m2), ref)
        if start and end and end <= start and not y2:
            try:
                end = date(start.year + 1, int(m2), int(d2))
            except ValueError:
                end = None
        if start and end and end > start:
            return start.isoformat(), end.isoformat()
        return None, None

    night_match = re.search(r"đêm\s+(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", prompt, re.IGNORECASE)
    if night_match:
        d1, m1, y1 = night_match.groups()
        start = date(int(y1), int(m1), int(d1)) if y1 else _resolve_day_month(int(d1), int(m1), ref)
        if start:
            return start.isoformat(), (start + timedelta(days=1)).isoformat()

    if re.search(r"\bcuối tuần này\b", prompt, re.IGNORECASE):
        days_until_saturday = (5 - ref.weekday()) % 7
        saturday = ref + timedelta(days=days_until_saturday)
        monday = saturday + timedelta(days=2)
        return saturday.isoformat(), monday.isoformat()

    if re.search(r"\bngày mai\b", prompt, re.IGNORECASE):
        tomorrow = ref + timedelta(days=1)
        return tomorrow.isoformat(), (tomorrow + timedelta(days=1)).isoformat()

    return None, None


def _extract_guests(prompt: str) -> int | None:
    if re.search(r"\bcặp đôi\b", prompt, re.IGNORECASE):
        return 2
    match = re.search(r"(\d+)\s*(?:người|khách)\b", prompt, re.IGNORECASE)
    if match:
        value = int(match.group(1))
        return value if value >= 1 else None
    return None


def _extract_prices(prompt: str) -> tuple[int | None, int | None]:
    between = re.search(
        r"(?:khoảng|từ)\s+(\d+(?:[.,]\d+)?)\s*(triệu|trieu|tr|k|nghìn|nghin|đồng|vnd)?\s+đến\s+(\d+(?:[.,]\d+)?)\s*(triệu|trieu|tr|k|nghìn|nghin|đồng|vnd)",
        prompt,
        re.IGNORECASE,
    )
    if between:
        raw_low, unit_low, raw_high, unit_high = between.groups()
        effective_low_unit = unit_low or unit_high
        low = _parse_number_token(raw_low, effective_low_unit)
        high = _parse_number_token(raw_high, unit_high)
        if low <= high:
            return low, high
        return None, None

    under = re.search(
        r"(?:dưới|tối đa|<=?)\s+(\d+(?:[.,]\d+)?)\s*(triệu|trieu|tr|k|nghìn|nghin|đồng|vnd)",
        prompt,
        re.IGNORECASE,
    )
    over = re.search(
        r"(?:trên|từ|tối thiểu|>=?)\s+(\d+(?:[.,]\d+)?)\s*(triệu|trieu|tr|k|nghìn|nghin|đồng|vnd)",
        prompt,
        re.IGNORECASE,
    )
    min_price = _parse_number_token(over.group(1), over.group(2)) if over else None
    max_price = _parse_number_token(under.group(1), under.group(2)) if under else None
    if min_price is not None and max_price is not None and min_price > max_price:
        return None, None
    return min_price, max_price


class FakeGeminiAdapter:
    """Deterministic fake Gemini adapter for unit tests and offline CI."""

    def __init__(self, simulate_error: str | None = None):
        self.simulate_error = simulate_error

    def parse_search_filters(self, prompt: str, reference_date: str) -> dict:
        if self.simulate_error == "timeout":
            raise AIProviderTimeoutError("Simulated Gemini timeout")
        if self.simulate_error == "rate_limit":
            raise AIProviderRateLimitError("Simulated Gemini rate limit")
        if self.simulate_error == "unavailable":
            raise AIProviderUnavailableError("Simulated Gemini unavailable")
        if self.simulate_error == "bad_response":
            raise AIProviderResponseError("Simulated malformed Gemini output")

        ref = date.fromisoformat(reference_date)
        city = None
        for pattern, canonical in CITY_PATTERNS:
            if pattern.search(prompt):
                city = canonical
                break

        try:
            check_in, check_out = _extract_dates(prompt, ref)
        except (ValueError, OverflowError):
            check_in, check_out = None, None
        guests = _extract_guests(prompt)
        min_price_vnd, max_price_vnd = _extract_prices(prompt)

        return {
            "city": city,
            "check_in": check_in,
            "check_out": check_out,
            "guests": guests,
            "min_price_vnd": min_price_vnd,
            "max_price_vnd": max_price_vnd,
        }

    def parse_recommendation(self, prompt, reference_date):
        expanded = re.sub(r"từ (\d{1,2}) đến (\d{1,2})(/\d{1,2}/\d{4})",
                          r"từ \1\3 đến \2\3", prompt, flags=re.I)
        filters = self.parse_search_filters(expanded, reference_date)
        if "ngày mai" in prompt.lower() and "đêm" not in prompt.lower():
            filters["check_out"] = None
        if filters["max_price_vnd"] and "dưới" in prompt.lower():
            filters["max_price_vnd"] -= 1
        terms = {"cafe": "cà phê|cafe", "restaurant": "nhà hàng", "bar": "bar", "pub": "pub",
                 "nightclub": "nightclub|hộp đêm", "nightlife": "nightlife|vui chơi về đêm",
                 "attraction": "điểm tham quan", "park": "công viên", "transport": "giao thông công cộng"}
        preferences, unresolved = [], []
        for target, pattern in terms.items():
            for match in re.finditer(r"(?:(không thích|bắt buộc gần|ưu tiên)\s+)?(?:gần\s+)?\b(?:" + pattern + r")\b", prompt, re.I):
                modifier = (match[1] or "").lower()
                if modifier in ("không thích", "bắt buộc gần"):
                    unresolved.append(dict(text=match[0], reason="unsupported"))
                else:
                    preferences.append(dict(target=target, priority="high" if modifier == "ưu tiên" else "normal"))
        for match in re.finditer(r"yên tĩnh|an toàn|gần chỗ chơi|\d+ phút đi bộ", prompt, re.I):
            unresolved.append(dict(text=match[0], reason="ambiguous" if "chỗ chơi" in match[0].lower() else "unsupported"))
        distances = list(re.finditer(r"(\d+(?:[.,]\d+)?)\s*(km|mét|m)\b", prompt, re.I))
        radius = None
        for match in distances:
            meters = float(match[1].replace(",", ".")) * (1000 if match[2].lower() == "km" else 1)
            if len(distances) == 1 and 100 <= meters <= 5000 and meters.is_integer():
                radius = int(meters)
            else:
                unresolved.append(dict(text=match[0], reason="ambiguous" if len(distances) > 1 else "unsupported"))
        return dict(filters=filters, radius_m=radius, preferences=preferences, unresolved=unresolved)
