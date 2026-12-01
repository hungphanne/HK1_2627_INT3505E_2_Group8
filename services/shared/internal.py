import http.client
import json
import os

from flask import current_app

from .security import issue_jwt
from .validation import InputError, resource_id

BIGINT_MAX = 2**63 - 1


def unavailable():
    return InputError(503, "DEPENDENCY_UNAVAILABLE", "A required service is unavailable")


def internal_request(target, method, path, body=None, allow_not_found=False):
    token = issue_jwt(current_app.name, audience=target, lifetime=30, internal=True)
    host = os.getenv(target.upper().replace("-", "_") + "_HOST", target)
    connection = http.client.HTTPConnection(host, port=8000, timeout=2)
    try:
        connection.request(method, path, body=json.dumps(body) if body is not None else None,
                           headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        response = connection.getresponse()
        not_found = allow_not_found and response.status == 404
        expected_type = "application/problem+json" if not_found else "application/json"
        if (response.status != 200 and not not_found) or response.headers.get_content_type() != expected_type:
            raise unavailable()
        raw = response.read(65537)
        if len(raw) > 65536:
            raise unavailable()
        result = json.loads(raw)
        if not_found:
            if (not isinstance(result, dict) or result.get("status") != 404 or
                    result.get("code") != "NOT_FOUND"):
                raise unavailable()
            raise InputError(404, "NOT_FOUND", "Room not found")
        return result
    except (OSError, http.client.HTTPException, ValueError):
        raise unavailable() from None
    finally:
        connection.close()


def room_snapshot(room_id):
    result = internal_request("hotel-service", "GET", f"/internal/v1/rooms/{room_id}/booking-snapshot",
                              allow_not_found=True)
    if not isinstance(result, dict) or result.keys() != {
        "room_id", "hotel_id", "active", "capacity", "price_per_night_vnd"
    }:
        raise unavailable()
    price, capacity = result["price_per_night_vnd"], result["capacity"]
    try:
        response_id = resource_id(result["room_id"], 400)
        resource_id(result["hotel_id"], 400)
    except InputError:
        raise unavailable() from None
    if (response_id != room_id or type(result["active"]) is not bool or
            type(capacity) is not int or not 1 <= capacity <= 20 or
            type(price) is not int or not 0 <= price <= BIGINT_MAX):
        raise unavailable()
    return result


def available_ids(room_ids, start, end):
    result = internal_request("booking-service", "POST", "/internal/v1/availability/check", {
        "room_ids": [str(room_id) for room_id in room_ids],
        "check_in": start.isoformat(), "check_out": end.isoformat(),
    })
    if not isinstance(result, dict) or result.keys() != {"available_room_ids"}:
        raise unavailable()
    ids = result["available_room_ids"]
    if not isinstance(ids, list):
        raise unavailable()
    try:
        normalized = {resource_id(value, 400) for value in ids}
    except InputError:
        raise unavailable() from None
    if len(normalized) != len(ids) or not normalized.issubset(room_ids):
        raise unavailable()
    return normalized
