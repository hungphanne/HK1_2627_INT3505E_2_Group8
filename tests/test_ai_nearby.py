from pathlib import Path
import sys
import types

import jsonschema
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = ROOT / "services"
AI_SERVICE_DIR = SERVICES_DIR / "ai-service"

for path in (str(SERVICES_DIR), str(AI_SERVICE_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

try:
    import shared.factory  # noqa: F401
except ModuleNotFoundError:
    stub_factory = types.ModuleType("shared.factory")
    stub_factory.create_service = lambda *args, **kwargs: None
    sys.modules["shared.factory"] = stub_factory

from shared.validation import InputError  # noqa: E402

from app.adapters.places_seed import SeedPlacesProvider  # noqa: E402
from app.ports import (  # noqa: E402
    PlacesProviderRateLimitError,
    PlacesProviderTimeoutError,
)
from app.services.nearby_service import get_nearby_places_for_hotel  # noqa: E402


DANANG_HOTEL_ID = "10000000-0000-4000-8000-000000000002"
HANOI_HOTEL_ID = "10000000-0000-4000-8000-000000000001"
MISSING_HOTEL_ID = "10000000-0000-4000-8000-000000000999"


class StubHotelClient:
    def __init__(self):
        self.hotels = {
            DANANG_HOTEL_ID: {
                "id": DANANG_HOTEL_ID,
                "name": "HotelGenie Đà Nẵng Demo",
                "city": "Đà Nẵng",
                "latitude": 16.0614,
                "longitude": 108.2240,
            },
            HANOI_HOTEL_ID: {
                "id": HANOI_HOTEL_ID,
                "name": "HotelGenie Hà Nội Demo",
                "city": "Hà Nội",
                "latitude": 21.0288,
                "longitude": 105.8522,
            },
        }

    def get_hotel(self, hotel_id: str) -> dict:
        if hotel_id not in self.hotels:
            raise InputError(404, "NOT_FOUND", "Hotel not found")
        return self.hotels[hotel_id]

    def list_hotels(self, filters: dict) -> list[dict]:
        return list(self.hotels.values())

    def list_hotel_rooms(self, hotel_id: str, filters: dict) -> list[dict]:
        return []


class FakeLivePlacesProvider:
    source = "osm"
    is_fallback = False

    def __init__(self, places=None, error=None):
        self._places = places if places is not None else []
        self._error = error

    def search_nearby(self, lat: float, lon: float, radius_m: int, category: str | None = None) -> list[dict]:
        if self._error is not None:
            raise self._error
        return self._places


def _normalize_nullable(node):
    if isinstance(node, dict):
        copy = {k: _normalize_nullable(v) for k, v in node.items() if k != "nullable"}
        if node.get("nullable") is True and isinstance(copy.get("type"), str):
            copy["type"] = [copy["type"], "null"]
        return copy
    if isinstance(node, list):
        return [_normalize_nullable(item) for item in node]
    return node


def _load_nearby_response_validator():
    spec = yaml.safe_load((ROOT / "docs" / "contracts" / "openapi-public.yaml").read_text(encoding="utf-8"))
    schemas = _normalize_nullable(spec["components"]["schemas"])
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$ref": "#/components/schemas/NearbyResponse",
        "components": {"schemas": schemas},
    }
    return jsonschema.Draft202012Validator(schema)


def test_seed_places_provider_filters_by_category_and_radius():
    hotel_client = StubHotelClient()
    seed_provider = SeedPlacesProvider()
    validator = _load_nearby_response_validator()

    # Default radius 1000m around Danang demo hotel: Cho Han (~723m) matches, Cho Con (~1311m) is excluded
    res_1000 = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category="food",
        radius_m=1000,
    )
    validator.validate(res_1000)
    assert res_1000["source"] == "seed"
    assert res_1000["is_fallback"] is True
    assert [p["provider_id"] for p in res_1000["data"]] == ["seed-dn-004"]
    assert all(p["source"] == "seed" and p["is_fallback"] is True for p in res_1000["data"])

    # Larger radius 1500m includes both Cho Han and Cho Con
    res_1500 = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category="food",
        radius_m=1500,
    )
    validator.validate(res_1500)
    assert [p["provider_id"] for p in res_1500["data"]] == ["seed-dn-004", "seed-dn-005"]

    # Without category filter, returns entertainment + food within 1000m in Hanoi
    res_hanoi = get_nearby_places_for_hotel(
        hotel_id=HANOI_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category=None,
        radius_m=1000,
    )
    validator.validate(res_hanoi)
    assert len(res_hanoi["data"]) >= 3
    assert all(p["category"] in {"food", "transport", "entertainment"} for p in res_hanoi["data"])


@pytest.mark.parametrize(
    "error",
    [
        PlacesProviderTimeoutError("timeout"),
        PlacesProviderRateLimitError("rate limit"),
    ],
)
def test_live_provider_error_falls_back_to_seed(error):
    hotel_client = StubHotelClient()
    live_provider = FakeLivePlacesProvider(error=error)
    seed_provider = SeedPlacesProvider()
    validator = _load_nearby_response_validator()

    result = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=live_provider,
        fallback_provider=seed_provider,
        category="food",
        radius_m=1000,
    )
    validator.validate(result)
    assert result["source"] == "seed"
    assert result["is_fallback"] is True
    assert len(result["data"]) == 1
    assert result["data"][0]["provider_id"] == "seed-dn-004"


def test_live_provider_empty_result_does_not_fallback():
    hotel_client = StubHotelClient()
    live_provider = FakeLivePlacesProvider(places=[])
    seed_provider = SeedPlacesProvider()
    validator = _load_nearby_response_validator()

    result = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=live_provider,
        fallback_provider=seed_provider,
        category="food",
        radius_m=1000,
    )
    validator.validate(result)
    assert result == {"data": [], "source": "osm", "is_fallback": False}


def test_live_provider_valid_places_strips_extra_fields():
    hotel_client = StubHotelClient()
    live_provider = FakeLivePlacesProvider(
        places=[
            {
                "provider_id": "osm-node-123",
                "name": "Bún chả cá Đà Nẵng",
                "category": "food",
                "latitude": 16.062,
                "longitude": 108.225,
                "address": "109 Nguyễn Chí Thanh, Đà Nẵng",
                "extra_raw_tag": "ignored",
            }
        ]
    )
    validator = _load_nearby_response_validator()

    result = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=live_provider,
        fallback_provider=SeedPlacesProvider(),
        category="food",
        radius_m=1000,
    )
    validator.validate(result)
    assert result["source"] == "osm"
    assert result["is_fallback"] is False
    assert "extra_raw_tag" not in result["data"][0]


def test_nearby_places_validation_and_not_found():
    hotel_client = StubHotelClient()
    seed_provider = SeedPlacesProvider()

    with pytest.raises(InputError) as exc_not_found:
        get_nearby_places_for_hotel(
            hotel_id=MISSING_HOTEL_ID,
            hotel_client=hotel_client,
            places_provider=seed_provider,
        )
    assert exc_not_found.value.status == 404

    with pytest.raises(InputError) as exc_cat:
        get_nearby_places_for_hotel(
            hotel_id=DANANG_HOTEL_ID,
            hotel_client=hotel_client,
            places_provider=seed_provider,
            category="shopping",
        )
    assert exc_cat.value.status == 400

    with pytest.raises(InputError) as exc_radius:
        get_nearby_places_for_hotel(
            hotel_id=DANANG_HOTEL_ID,
            hotel_client=hotel_client,
            places_provider=seed_provider,
            radius_m=50,
        )
    assert exc_radius.value.status == 400
