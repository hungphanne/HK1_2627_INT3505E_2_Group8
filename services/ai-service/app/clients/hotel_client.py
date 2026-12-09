import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request

from shared.validation import InputError

from ..geo import validate_timeout_seconds

logger = logging.getLogger(__name__)


def _unavailable():
    return InputError(503, "DEPENDENCY_UNAVAILABLE", "Hotel service is unavailable")


class HttpHotelClient:
    """HTTP client calling public Hotel Service endpoints inside the backend network."""

    def __init__(self, base_url: str | None = None, timeout_seconds: float = 8.0):
        raw_url = base_url or os.getenv("HOTEL_SERVICE_URL", "http://hotel-service:8000")
        self.base_url = raw_url.rstrip("/")
        self.timeout_seconds = validate_timeout_seconds(
            timeout_seconds,
            name="HOTEL_SERVICE_TIMEOUT_SECONDS",
            error_cls=ValueError,
        )

    def _get_json(self, path: str, params: dict) -> dict:
        clean_params = {k: str(v) for k, v in params.items() if v is not None}
        query = urllib.parse.urlencode(clean_params)
        url = f"{self.base_url}{path}" + (f"?{query}" if query else "")
        request = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                if response.status != 200:
                    logger.warning("hotel_service_non_200 url=%s status=%s", url, response.status)
                    raise _unavailable()
                raw = response.read(1_048_576)
        except urllib.error.HTTPError as exc:
            err_body = exc.read(512).decode("utf-8", errors="replace")
            logger.warning("hotel_service_http_error url=%s status=%s body=%s", url, exc.code, err_body)
            raise _unavailable() from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning("hotel_service_request_failed url=%s error=%r", url, exc)
            raise _unavailable() from None

        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise _unavailable() from None
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise _unavailable()
        return data

    def get_hotel(self, hotel_id: str) -> dict:
        url = f"{self.base_url}/api/v1/hotels/{hotel_id}"
        request = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                if response.status != 200:
                    logger.warning("hotel_service_non_200 url=%s status=%s", url, response.status)
                    raise _unavailable()
                raw = response.read(1_048_576)
        except urllib.error.HTTPError as exc:
            err_body = exc.read(512).decode("utf-8", errors="replace")
            if exc.code == 404:
                try:
                    problem_body = json.loads(err_body)
                except ValueError:
                    problem_body = {}
                if isinstance(problem_body, dict) and problem_body.get("code") == "NOT_FOUND":
                    raise InputError(404, "NOT_FOUND", "Hotel not found") from None
            logger.warning("hotel_service_http_error url=%s status=%s body=%s", url, exc.code, err_body)
            raise _unavailable() from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning("hotel_service_request_failed url=%s error=%r", url, exc)
            raise _unavailable() from None

        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise _unavailable() from None
        if not isinstance(data, dict) or "id" not in data:
            raise _unavailable()
        return data

    def list_hotels(self, filters: dict) -> list[dict]:
        params = {
            "city": filters.get("city"),
            "check_in": filters.get("check_in"),
            "check_out": filters.get("check_out"),
            "guests": filters.get("guests"),
            "min_price_vnd": filters.get("min_price_vnd"),
            "max_price_vnd": filters.get("max_price_vnd"),
            "per_page": 100,
        }
        return self._get_json("/api/v1/hotels", params)["data"]

    def list_hotel_rooms(self, hotel_id: str, filters: dict) -> list[dict]:
        params = {
            "check_in": filters.get("check_in"),
            "check_out": filters.get("check_out"),
            "guests": filters.get("guests"),
            "min_price_vnd": filters.get("min_price_vnd"),
            "max_price_vnd": filters.get("max_price_vnd"),
            "per_page": 100,
        }
        return self._get_json(f"/api/v1/hotels/{hotel_id}/rooms", params)["data"]
