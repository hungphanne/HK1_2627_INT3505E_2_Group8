import re

from ..geo import CATEGORY_LABELS_VI
from ..ports import (
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)

_DISTANCE_PATTERN = re.compile(r"\b\d+(?:,\d+)?\s*(?:m|km)\b")


class FakePlacesExplainer:
    """Deterministic offline AI explainer grounded strictly in verified provider fields.

    Used as the default explainer when AI_PROVIDER=fake so the default runtime stack
    executes the full FR-PLACE-04 ranking/explanation + grounding pipeline without
    external credentials or unverified claims.
    """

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

    def explain_places(
        self, candidates: list[dict], preference: str | None = None
    ) -> dict:
        self._raise_if_simulated_error()

        indexed = list(enumerate(candidates))
        if preference:
            indexed.sort(
                key=lambda pair: (
                    0 if pair[1].get("category") == preference else 1,
                    pair[0],
                )
            )

        items: list[dict] = []
        for _, candidate in indexed:
            pid = str(candidate["provider_id"])
            category = str(candidate.get("category") or "")
            cat_label = CATEGORY_LABELS_VI.get(category)
            address = candidate.get("address")
            clean_address = address.strip() if isinstance(address, str) and address.strip() else None

            raw_expl = str(candidate.get("explanation") or "")
            dist_match = _DISTANCE_PATTERN.search(raw_expl)
            dist_text = dist_match.group(0) if dist_match else None

            if dist_text:
                prefix = f"Địa điểm {cat_label} cách" if cat_label else "Cách"
                if clean_address:
                    explanation = f"{prefix} khách sạn khoảng {dist_text} ({clean_address})."
                else:
                    explanation = f"{prefix} khách sạn khoảng {dist_text}."
            else:
                explanation = raw_expl

            items.append(
                {
                    "provider_id": pid,
                    "explanation": explanation,
                }
            )

        return {"items": items}
