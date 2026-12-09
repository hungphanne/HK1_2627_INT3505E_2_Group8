"""Gateway contract checks for the integrated Search and Nearby routes."""
import pytest

from test_core_api import PROJECT, catalog, http, verify_isolated_gateway

pytestmark = pytest.mark.skipif(not PROJECT.startswith("hotelgenie-phase2-"),
                                reason="Requires a disposable Phase 2 Compose project")

SEARCH = "/api/v1/ai/searches"


def test_search_uses_real_catalog_and_availability():
    _, result, _ = http("POST", SEARCH, body={"prompt":
        "Tìm phòng ở Đà Nẵng cho 2 người ngày mai"})
    assert result["availability_verified"] and result["rooms"]
    filters = result["filters"]
    hotels_path = "/api/v1/hotels?page=1&per_page=100"
    _, hotels, _ = http("GET", hotels_path)
    danang_ids = {hotel["id"] for hotel in hotels["data"] if hotel["city"] == filters["city"]}
    assert danang_ids
    for room in result["rooms"]:
        assert room["hotel_id"] in danang_ids
        _, stored, _ = http("GET", "/api/v1/rooms/" + room["id"])
        assert room["price_per_night_vnd"] == stored["price_per_night_vnd"]
        assert room["active"] and room["capacity"] >= filters["guests"]


def test_search_requests_clarification_for_impossible_date():
    _, result, _ = http("POST", SEARCH, body={"prompt":
        "Tìm phòng ở Đà Nẵng cho 2 người từ 31/02/2027 đến 02/03/2027"})
    assert result["needs_clarification"] and not result["availability_verified"]
    assert result["rooms"] == []
    assert set(result["clarification_fields"]) == {"check_in", "check_out"}


def test_nearby_seed_response_and_errors(catalog):
    _, hotels, _ = http("GET", "/api/v1/hotels?per_page=100")
    hotel = next(item for item in hotels["data"] if item["city"] == "Đà Nẵng")
    prefix = f"/api/v1/hotels/{hotel['id']}/nearby-places"
    _, result, _ = http("GET", prefix + "?category=food&radius_m=1500")
    assert result["source"] == "seed" and result["is_fallback"]
    assert result["data"]
    for item in result["data"]:
        assert item["provider_id"].startswith("seed-") and item["category"] == "food"
        assert item["source"] == "seed" and item["is_fallback"] and item["explanation"]
    http("GET", prefix + "?radius_m=99", expected=400, code="INVALID_REQUEST")
    http("GET", "/api/v1/hotels/99999999-0000-4000-8000-000000000999/nearby-places",
         expected=404, code="NOT_FOUND")
