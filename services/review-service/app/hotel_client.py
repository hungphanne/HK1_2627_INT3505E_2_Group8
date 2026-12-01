"""Use Hotel's existing public API without extending its internal contract."""
import http.client
import json
import os

from shared.validation import InputError


def require_hotel(hotel_id):
    connection = http.client.HTTPConnection(os.getenv("HOTEL_SERVICE_HOST", "hotel-service"),
                                            port=8000, timeout=2)
    try:
        connection.request("GET", f"/api/v1/hotels/{hotel_id}", headers={"Accept": "application/json"})
        response = connection.getresponse()
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("Oversized Hotel response")
        body = json.loads(raw)
        if (response.status == 404 and response.headers.get_content_type() == "application/problem+json"
                and isinstance(body, dict) and body.get("status") == 404 and body.get("code") == "NOT_FOUND"):
            raise InputError(404, "NOT_FOUND", "Hotel not found")
        if (response.status != 200 or response.headers.get_content_type() != "application/json"
                or not isinstance(body, dict) or body.get("id") != str(hotel_id)):
            raise ValueError("Invalid Hotel response")
    except (OSError, http.client.HTTPException, ValueError):
        # The existing Review contract specifies 500 for server/dependency failures.
        raise InputError(500, "DEPENDENCY_UNAVAILABLE", "Hotel service is unavailable") from None
    finally:
        connection.close()
