import http.client
import json
from pathlib import Path
import socket
import urllib.error
import urllib.parse
import urllib.request

from ..geo import validate_timeout_seconds
from ..ports import (
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
)

DEFAULT_NEARBY_EXPLAIN_PROMPT = """Bạn là trợ lý xếp hạng và diễn giải địa điểm gần khách sạn cho HotelGenie.
Chỉ chọn provider_id có trong candidates. Viết 1 câu explanation ngắn bằng tiếng Việt CHỈ dựa trên name, category, khoảng cách đo được và address (nếu có) trong đầu vào.
Không bịa giờ mở cửa, giá cả, số sao, thực đơn, đặc sản, độ nổi tiếng hay thông tin không có trong đầu vào.
Trả về duy nhất JSON: {"items": [{"provider_id": "...", "explanation": "..."}]}."""


def _load_nearby_explain_prompt() -> str:
    candidate = Path(__file__).resolve().parents[1] / "prompts" / "nearby-explain-system-prompt.txt"
    if candidate.is_file():
        lines = [
            line for line in candidate.read_text(encoding="utf-8").splitlines()
            if not line.startswith("#")
        ]
        content = "\n".join(lines).strip()
        if content:
            return content
    return DEFAULT_NEARBY_EXPLAIN_PROMPT


def _strip_markdown_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if text.endswith("```"):
            text = text[:-3]
    return text.strip()


class LivePlacesExplainer:
    """Live Gemini REST API adapter for FR-PLACE-04 nearby ranking & explanation."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash",
        timeout_seconds: float = 10.0,
    ):
        self.api_key = (api_key or "").strip()
        self.model = (model or "gemini-3.5-flash").strip()
        self.timeout_seconds = validate_timeout_seconds(
            timeout_seconds,
            name="AI_REQUEST_TIMEOUT_SECONDS",
            error_cls=AIProviderUnavailableError,
        )

    def explain_places(
        self, candidates: list[dict], preference: str | None = None
    ) -> dict:
        if not self.api_key:
            raise AIProviderUnavailableError("GEMINI_API_KEY is not configured")

        prompt_candidates = [
            {
                "provider_id": c["provider_id"],
                "name": c["name"],
                "category": c["category"],
                **({"address": c["address"]} if c.get("address") else {}),
                **({"explanation": c["explanation"]} if c.get("explanation") else {}),
            }
            for c in candidates
        ]
        user_payload = json.dumps(
            {"preference": preference, "candidates": prompt_candidates},
            ensure_ascii=False,
        )
        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{urllib.parse.quote(self.model, safe='')}:generateContent"
            f"?key={urllib.parse.quote(self.api_key, safe='')}"
        )
        payload = {
            "system_instruction": {"parts": [{"text": _load_nearby_explain_prompt()}]},
            "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
                "responseSchema": {
                    "type": "OBJECT",
                    "properties": {
                        "items": {
                            "type": "ARRAY",
                            "items": {
                                "type": "OBJECT",
                                "properties": {
                                    "provider_id": {"type": "STRING"},
                                    "explanation": {"type": "STRING"},
                                },
                                "required": ["provider_id", "explanation"],
                            },
                        }
                    },
                    "required": ["items"],
                },
            },
        }
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw_body = response.read(262_144)
        except urllib.error.HTTPError as exc:
            err_detail = exc.read().decode("utf-8", errors="replace")[:300]
            if exc.code == 429:
                raise AIProviderRateLimitError("Gemini API rate limit exceeded") from None
            if exc.code in {500, 502, 503}:
                raise AIProviderUnavailableError(f"Gemini API HTTP {exc.code}") from None
            if exc.code == 504:
                raise AIProviderTimeoutError("Gemini API gateway timeout") from None
            raise AIProviderResponseError(f"Gemini API HTTP {exc.code}: {err_detail}") from None
        except (TimeoutError, socket.timeout):
            raise AIProviderTimeoutError("Gemini API request timed out") from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise AIProviderTimeoutError("Gemini API request timed out") from None
            raise AIProviderUnavailableError("Unable to reach Gemini API") from None
        except (http.client.HTTPException, OSError):
            raise AIProviderUnavailableError("Gemini API connection failed") from None

        try:
            body = json.loads(raw_body.decode("utf-8"))
            parts = body["candidates"][0]["content"]["parts"]
            if not isinstance(parts, list) or any(not isinstance(part, dict) for part in parts):
                raise TypeError("Gemini parts must be an array of objects")
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            parsed = json.loads(_strip_markdown_fences(text))
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIProviderResponseError("Gemini API returned invalid JSON") from exc

        if not isinstance(parsed, dict) or not isinstance(parsed.get("items"), list):
            raise AIProviderResponseError("Gemini API output must contain an items list")
        return parsed
