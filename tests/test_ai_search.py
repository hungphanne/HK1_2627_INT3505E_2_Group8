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
from app.ports import AIProviderResponseError  # noqa: E402
from app.services.search_service import (  # noqa: E402
    search_rooms_natural_language,
    validate_and_normalize_filters,
)


class StubHotelClient:
    def __init__(self):
        self.called_with = []
        self.hotels = [
            {
                "id": "10000000-0000-4000-8000-000000000002",
                "name": "Danang Riverfront",
                "city": "Đà Nẵng",
            }
        ]
        self.rooms_by_hotel = {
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
