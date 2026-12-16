import http.client
import json
import logging
import os
from time import monotonic
import urllib.error
import urllib.parse
import urllib.request

from shared.validation import InputError

from ..geo import validate_timeout_seconds
from ..ports import DependencyUnavailableError
from ..services.search_service import validate_hotel_item, validate_room_item

logger = logging.getLogger(__name__)


def _unavailable(detail: str = "Hotel service is unavailable"):
    return DependencyUnavailableError(detail)


class HttpHotelClient:
    """HTTP client calling public Hotel Service endpoints inside the backend network."""

    def __init__(self, base_url: str | None = None, timeout_seconds: float = 8.0, *, deadline=None, paginate=False):
        raw_url = base_url or os.getenv("HOTEL_SERVICE_URL", "http://hotel-service:8000")
        self.base_url = raw_url.rstrip("/")
        self.timeout_seconds = validate_timeout_seconds(
            timeout_seconds, name="HOTEL_SERVICE_TIMEOUT_SECONDS", error_cls=ValueError,
        )
        self.paginate = paginate
        self.deadline = deadline

    def _get_json(self, path: str, params: dict, *, allow_not_found=False) -> dict:
        clean_params = {k: str(v) for k, v in params.items() if v is not None}
        query = urllib.parse.urlencode(clean_params)
        url = f"{self.base_url}{path}" + (f"?{query}" if query else "")
        request = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        timeout = self.timeout_seconds
        if self.deadline is not None:
            timeout = min(timeout, self.deadline - monotonic())
            if timeout <= 0:
                raise _unavailable("AI Search deadline exhausted before Hotel request")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    logger.warning("hotel_service_non_200 status=%s", response.status)
                    raise _unavailable()
                raw = response.read(1_048_576)
                if self.deadline is not None and monotonic() >= self.deadline:
                    raise _unavailable("AI Search deadline exhausted during Hotel request")
        except urllib.error.HTTPError as exc:
            err_body = exc.read(512).decode("utf-8", errors="replace")
            if allow_not_found and exc.code == 404:
                try:
                    error = json.loads(err_body)
                except ValueError:
                    error = None
                if isinstance(error, dict) and error.get("code") == "NOT_FOUND":
                    raise InputError(404, "NOT_FOUND", "Hotel not found") from None
            logger.warning("hotel_service_http_error status=%s", exc.code)
            raise _unavailable() from None
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            logger.warning("hotel_service_request_failed error_type=%s", type(exc).__name__)
            raise _unavailable() from None

        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise _unavailable() from None
        if not isinstance(data, dict):
            raise _unavailable()
        return data

    def get_hotel(self, hotel_id: str) -> dict:
        try:
            hotel = self._get_json(f"/api/v1/hotels/{hotel_id}", {}, allow_not_found=True)
            if hotel.get("id") != hotel_id:
                raise _unavailable()
        except DependencyUnavailableError:
            raise InputError(503, "DEPENDENCY_UNAVAILABLE", "Hotel service is unavailable") from None
        return hotel

    def _get_page(self, path: str, params: dict) -> list:
        if not self.paginate:
            items = self._get_json(path, params).get("data")
            if not isinstance(items, list):
                raise _unavailable()
            return items
        rows = []
        seen = set()
        page = 1
        while True:
            payload = self._get_json(path, {**params, "page": page})
            items = payload.get("data")
            pagination = payload.get("pagination")
            total = pagination.get("total") if isinstance(pagination, dict) else None
            if not isinstance(items, list) or type(total) is not int or total < 0:
                raise _unavailable()
            for item in items:
                ident = item.get("id") if isinstance(item, dict) else None
                if not isinstance(ident, str) or ident.lower() in seen:
                    raise _unavailable()
                seen.add(ident.lower())
            rows.extend(items)
            if len(rows) == total:
                return rows
            if not items or len(rows) > total:
                raise _unavailable()
            page += 1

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
        return [validate_hotel_item(item) for item in self._get_page("/api/v1/hotels", params)]

    def list_hotel_rooms(self, hotel_id: str, filters: dict) -> list[dict]:
        params = {
            "check_in": filters.get("check_in"),
            "check_out": filters.get("check_out"),
            "guests": filters.get("guests"),
            "min_price_vnd": filters.get("min_price_vnd"),
            "max_price_vnd": filters.get("max_price_vnd"),
            "per_page": 100,
        }
        return [
            validate_room_item(item)
            for item in self._get_page(f"/api/v1/hotels/{hotel_id}/rooms", params)
        ]
