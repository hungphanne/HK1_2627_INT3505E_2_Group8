import io
import json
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

from app.adapters.gemini_fake import FakeGeminiAdapter  # noqa: E402
from app.clients.hotel_client import HttpHotelClient  # noqa: E402
from app.ports import AIProviderResponseError, DependencyUnavailableError  # noqa: E402
from app.services.search_service import (  # noqa: E402
    search_rooms_natural_language,
    validate_and_normalize_filters,
)


class StubHotelClient:
    def __init__(self, hotels=None, rooms_by_hotel=None):
        self.called_with = []
        self.hotels = (
            [
                {
                    "id": "10000000-0000-4000-8000-000000000002",
                    "name": "Danang Riverfront",
                    "city": "Đà Nẵng",
                    "address": "12 Bạch Đằng, Đà Nẵng",
                    "latitude": 16.0678,
                    "longitude": 108.2208,
                }
            ]
            if hotels is None
            else hotels
        )
        self.rooms_by_hotel = (
            {
                "10000000-0000-4000-8000-000000000002": [
                    {
                        "id": "20000000-0000-4000-8000-000000000007",
                        "hotel_id": "10000000-0000-4000-8000-000000000002",
                        "name": "Standard Double",
                        "capacity": 2,
                        "price_per_night_vnd": 800000,
                        "active": True,
                        "extra_internal_field": "should_be_stripped",
                    }
                ]
            }
            if rooms_by_hotel is None
            else rooms_by_hotel
        )

    def list_hotels(self, filters: dict) -> list[dict]:
        self.called_with.append(("hotels", filters))
        return self.hotels

    def list_hotel_rooms(self, hotel_id: str, filters: dict) -> list[dict]:
        self.called_with.append(("rooms", hotel_id, filters))
        return self.rooms_by_hotel.get(hotel_id, [])


def _normalize_nullable(node):
    if isinstance(node, dict):
        copy = {k: _normalize_nullable(v) for k, v in node.items() if k != "nullable"}
        if node.get("nullable") is True and isinstance(copy.get("type"), str):
            copy["type"] = [copy["type"], "null"]
        return copy
    if isinstance(node, list):
        return [_normalize_nullable(item) for item in node]
    return node


def _load_openapi_response_validator():
    spec = yaml.safe_load((ROOT / "docs" / "contracts" / "openapi-public.yaml").read_text(encoding="utf-8"))
    schemas = _normalize_nullable(spec["components"]["schemas"])
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$ref": "#/components/schemas/AISearchResponse",
        "components": {"schemas": schemas},
    }
    return jsonschema.Draft202012Validator(schema)


def test_eval_cases_with_fake_adapter():
    eval_data = json.loads((ROOT / "docs" / "ai" / "search-eval-cases.json").read_text(encoding="utf-8"))
    reference_date = eval_data["reference_date"]
    adapter = FakeGeminiAdapter()
    validator = _load_openapi_response_validator()

    for case in eval_data["cases"]:
        hotel_client = StubHotelClient()
        result = search_rooms_natural_language(
            prompt=case["prompt"],
            gemini_adapter=adapter,
            hotel_client=hotel_client,
            reference_date=reference_date,
        )
        assert result["filters"] == case["expected_filters"], f"Failed filters for {case['id']}"
        assert result["needs_clarification"] is case["expected_needs_clarification"], f"Failed clarification for {case['id']}"
        if case["expected_needs_clarification"]:
            assert result["clarification_fields"] == case["expected_clarification_fields"]
            assert result["rooms"] == []
            assert result["availability_verified"] is False
            assert hotel_client.called_with == []
        else:
            assert result["clarification_fields"] == []
            assert result["availability_verified"] is True
            assert len(result["rooms"]) == 1
            assert set(result["rooms"][0].keys()) == {
                "id",
                "hotel_id",
                "name",
                "capacity",
                "price_per_night_vnd",
                "active",
            }
            assert len(hotel_client.called_with) == 2

        validator.validate(result)


@pytest.mark.parametrize(
    "bad_filters",
    [
        {"city": "Hà Nội", "unexpected_key": 1},
        {
            "city": "Hà Nội",
            "check_in": "2026-12-20",
            "check_out": "2026-12-20",
            "guests": 2,
            "min_price_vnd": None,
            "max_price_vnd": None,
        },
        {
            "city": "Hà Nội",
            "check_in": None,
            "check_out": None,
            "guests": True,
            "min_price_vnd": None,
            "max_price_vnd": None,
        },
        {
            "city": "Hà Nội",
            "check_in": None,
            "check_out": None,
            "guests": 0,
            "min_price_vnd": None,
            "max_price_vnd": None,
        },
        {
            "city": "Hà Nội",
            "check_in": None,
            "check_out": None,
            "guests": 2,
            "min_price_vnd": 2_000_000,
            "max_price_vnd": 1_000_000,
        },
    ],
)
def test_validate_and_normalize_filters_rejects_invalid_ai_output(bad_filters):
    with pytest.raises(AIProviderResponseError):
        validate_and_normalize_filters(bad_filters)


@pytest.mark.parametrize(
    "bad_hotels",
    [
        [None],
        ["not-an-object"],
        [{"id": "not-a-uuid", "name": "Hotel", "city": "Đà Nẵng", "address": "1 A", "latitude": 16.0, "longitude": 108.0}],
        [{"id": "10000000-0000-4000-8000-000000000002", "name": "", "city": "Đà Nẵng", "address": "1 A", "latitude": 16.0, "longitude": 108.0}],
        [{"id": "10000000-0000-4000-8000-000000000002", "name": "Hotel", "city": "Đà Nẵng", "address": "1 A", "latitude": 999, "longitude": 108.0}],
    ],
)
def test_malformed_hotel_dependency_raises_503_error(bad_hotels):
    adapter = FakeGeminiAdapter()
    hotel_client = StubHotelClient(hotels=bad_hotels)
    with pytest.raises(DependencyUnavailableError):
        search_rooms_natural_language(
            prompt="Phòng ở Đà Nẵng cho 2 người từ 19/12 đến 21/12",
            gemini_adapter=adapter,
            hotel_client=hotel_client,
            reference_date="2026-11-23",
        )


@pytest.mark.parametrize(
    "bad_rooms",
    [
        [None],
        ["not-an-object"],
        [{"id": "bad-uuid", "hotel_id": "10000000-0000-4000-8000-000000000002", "name": "Room", "capacity": 2, "price_per_night_vnd": 800000, "active": True}],
        [{"id": "20000000-0000-4000-8000-000000000007", "hotel_id": "10000000-0000-4000-8000-000000000002", "name": "Room", "capacity": "2", "price_per_night_vnd": 800000, "active": True}],
        [{"id": "20000000-0000-4000-8000-000000000007", "hotel_id": "10000000-0000-4000-8000-000000000002", "name": "Room", "capacity": 2, "price_per_night_vnd": -1, "active": True}],
        [{"id": "20000000-0000-4000-8000-000000000007", "hotel_id": "10000000-0000-4000-8000-000000000002", "name": "Room", "capacity": 2, "price_per_night_vnd": 800000, "active": "true"}],
    ],
)
def test_malformed_room_dependency_raises_503_error(bad_rooms):
    adapter = FakeGeminiAdapter()
    hotel_client = StubHotelClient(
        rooms_by_hotel={"10000000-0000-4000-8000-000000000002": bad_rooms}
    )
    with pytest.raises(DependencyUnavailableError):
        search_rooms_natural_language(
            prompt="Phòng ở Đà Nẵng cho 2 người từ 19/12 đến 21/12",
            gemini_adapter=adapter,
            hotel_client=hotel_client,
            reference_date="2026-11-23",
        )


def test_http_hotel_client_rejects_malformed_200_payload(monkeypatch):
    client = HttpHotelClient(base_url="http://hotel-service:8000")

    monkeypatch.setattr(client, "_get_json", lambda path, params: {"data": [None]})
    with pytest.raises(DependencyUnavailableError):
        client.list_hotels({"city": "Đà Nẵng"})

    monkeypatch.setattr(client, "_get_json", lambda path, params: {"data": [{"id": "bad"}]})
    with pytest.raises(DependencyUnavailableError):
        client.list_hotel_rooms("10000000-0000-4000-8000-000000000002", {})



@pytest.mark.parametrize("invalid", ["null_hotel", "room_other_hotel"])
def test_search_route_returns_503_for_malformed_catalog(monkeypatch, invalid):
    from flask import Flask

    from app.api.routes import search_hotels_natural_language
    from shared.http import configure_http

    app = Flask(__name__)
    configure_http(app, "ai-service")
    app.add_url_rule("/search", view_func=search_hotels_natural_language, methods=["POST"])
    app.config["AI_PROVIDER"] = "fake"
    stored = StubHotelClient()
    hotel = stored.hotels[0]
    room = dict(stored.rooms_by_hotel[hotel["id"]][0], hotel_id="10000000-0000-4000-8000-000000000001")
    documents = iter([{"data": [None if invalid == "null_hotel" else hotel]}, {"data": [room]}])
    def hotel_response(*args, **kwargs):
        response = io.BytesIO(json.dumps(next(documents)).encode())
        response.status = 200
        return response

    monkeypatch.setattr("urllib.request.urlopen", hotel_response)
    response = app.test_client().post("/search", json={"prompt":
        "Tìm phòng ở Đà Nẵng cho 2 người ngày mai"})
    assert response.status_code == 503
    assert response.mimetype == "application/problem+json"
    assert response.json["code"] == "DEPENDENCY_UNAVAILABLE"
