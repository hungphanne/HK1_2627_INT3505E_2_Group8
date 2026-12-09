import http.client
import io
import json
import logging
from pathlib import Path
import socket
import sys
import types
import urllib.error

from flask import Flask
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

from shared.http import configure_http, problem  # noqa: E402
from shared.validation import InputError  # noqa: E402

from app.adapters.places_explainer_fake import FakePlacesExplainer  # noqa: E402
from app.adapters.places_explainer_live import LivePlacesExplainer  # noqa: E402
from app.adapters.places_osm import OsmPlacesProvider  # noqa: E402
from app.adapters.places_seed import SeedPlacesProvider  # noqa: E402
from app.api.routes import OPERATIONS  # noqa: E402
from app.clients.hotel_client import HttpHotelClient  # noqa: E402
from app.geo import validate_timeout_seconds  # noqa: E402
from app.ports import (  # noqa: E402
    AIProviderRateLimitError,
    AIProviderResponseError,
    AIProviderTimeoutError,
    AIProviderUnavailableError,
    PlacesProviderRateLimitError,
    PlacesProviderResponseError,
    PlacesProviderTimeoutError,
    PlacesProviderUnavailableError,
)
from app.services.nearby_service import (  # noqa: E402
    get_nearby_places_for_hotel,
    rank_and_explain_places,
    verify_grounded_explanation,
)


DANANG_HOTEL_ID = "10000000-0000-4000-8000-000000000002"
HANOI_HOTEL_ID = "10000000-0000-4000-8000-000000000001"
BAD_COORDS_HOTEL_ID = "10000000-0000-4000-8000-000000000099"
MISSING_HOTEL_ID = "10000000-0000-4000-8000-000000000999"


class StubHotelClient:
    def __init__(self, fail_unavailable: bool = False):
        self.fail_unavailable = fail_unavailable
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
            BAD_COORDS_HOTEL_ID: {
                "id": BAD_COORDS_HOTEL_ID,
                "name": "HotelGenie Missing Coords",
                "city": "Đà Nẵng",
                "latitude": None,
                "longitude": 108.2240,
            },
        }

    def get_hotel(self, hotel_id: str) -> dict:
        if self.fail_unavailable:
            raise InputError(503, "DEPENDENCY_UNAVAILABLE", "Hotel service is unavailable")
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


class FakeExplainer:
    def __init__(self, response=None, error=None):
        self._response = response
        self._error = error
        self.calls = []

    def explain_places(self, candidates: list[dict], preference: str | None = None) -> dict:
        self.calls.append((candidates, preference))
        if self._error is not None:
            raise self._error
        return self._response


class _FakeHttpResponse:
    def __init__(self, body: bytes, status: int = 200):
        self._body = body
        self.status = status

    def read(self, _limit: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _normalize_nullable(node):
    if isinstance(node, dict):
        copy = {k: _normalize_nullable(v) for k, v in node.items() if k != "nullable"}
        if node.get("nullable") is True and isinstance(copy.get("type"), str):
            copy["type"] = [copy["type"], "null"]
        return copy
    if isinstance(node, list):
        return [_normalize_nullable(item) for item in node]
    return node


def _load_schema_validator(schema_name: str):
    spec = yaml.safe_load((ROOT / "docs" / "contracts" / "openapi-public.yaml").read_text(encoding="utf-8"))
    schemas = _normalize_nullable(spec["components"]["schemas"])
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$ref": f"#/components/schemas/{schema_name}",
        "components": {"schemas": schemas},
    }
    return jsonschema.Draft202012Validator(schema)


def _load_nearby_response_validator():
    return _load_schema_validator("NearbyResponse")


def _load_problem_validator():
    return _load_schema_validator("Problem")


def _create_nearby_test_app(
    hotel_client=None,
    places_provider=None,
    fallback_provider="DEFAULT",
    explainer=None,
    config=None,
):
    app = Flask("ai-service-test", static_folder=None)
    app.config["TESTING"] = True
    if config:
        app.config.update(config)
    configure_http(app, "ai-service")

    @app.errorhandler(InputError)
    def invalid_input(error):
        return problem(error.status, error.code, error.detail)

    for name, method, rule, _policy, *handlers in OPERATIONS:
        handler = handlers[0] if handlers else None
        if handler is None:
            continue
        app.add_url_rule(rule, name, handler, methods=[method])

    if hotel_client is not None:
        app.extensions["hotel_client"] = hotel_client
    if places_provider is not None:
        app.extensions["places_provider"] = places_provider
    if fallback_provider != "DEFAULT":
        app.extensions["places_fallback_provider"] = fallback_provider
    if explainer is not None:
        app.extensions["places_explainer"] = explainer
    return app


def _assert_problem_response(response, expected_status: int, expected_code: str | None = None):
    validator = _load_problem_validator()
    assert response.status_code == expected_status
    assert response.mimetype == "application/problem+json"
    body = response.get_json()
    validator.validate(body)
    assert body["status"] == expected_status
    assert response.headers["X-Request-ID"] == body["request_id"]
    if expected_code is not None:
        assert body["code"] == expected_code
    return body


# ---------------------------------------------------------------------------
# 1. Canonical Seed & SeedPlacesProvider tests
# ---------------------------------------------------------------------------


def test_canonical_seed_single_source_and_valid_schema():
    canonical = ROOT / "docs" / "data-design" / "places_seed.json"
    duplicate = AI_SERVICE_DIR / "app" / "data" / "places_seed.json"
    dockerfile = (AI_SERVICE_DIR / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")

    assert canonical.is_file(), "Canonical docs/data-design/places_seed.json must exist"
    assert not duplicate.exists(), "Duplicate services/ai-service/app/data/places_seed.json must not exist"
    assert "COPY docs/data-design/places_seed.json ./app/data/places_seed.json" in dockerfile
    assert "!docs/data-design/places_seed.json" in dockerignore

    payload = json.loads(canonical.read_text(encoding="utf-8"))
    assert payload["categories"] == ["food", "transport", "entertainment"]
    places = payload["places"]
    assert len(places) >= 14
    seen_ids = set()
    for place in places:
        assert isinstance(place["provider_id"], str) and place["provider_id"].strip()
        assert place["provider_id"] not in seen_ids
        seen_ids.add(place["provider_id"])
        assert isinstance(place["name"], str) and place["name"].strip()
        assert place["category"] in {"food", "transport", "entertainment"}
        assert -90.0 <= float(place["latitude"]) <= 90.0
        assert -180.0 <= float(place["longitude"]) <= 180.0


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

    # Larger radius 1500m includes both Cho Han and Cho Con ordered by distance
    res_1500 = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category="food",
        radius_m=1500,
    )
    validator.validate(res_1500)
    assert [p["provider_id"] for p in res_1500["data"]] == ["seed-dn-004", "seed-dn-005"]

    # Transport in Danang: 1000m is empty, 2000m returns Ga Da Nang (~1935m)
    res_dn_transport_1000 = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category="transport",
        radius_m=1000,
    )
    validator.validate(res_dn_transport_1000)
    assert res_dn_transport_1000 == {"data": [], "source": "seed", "is_fallback": True}

    res_dn_transport_2000 = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category="transport",
        radius_m=2000,
    )
    validator.validate(res_dn_transport_2000)
    assert [p["provider_id"] for p in res_dn_transport_2000["data"]] == ["seed-dn-006"]

    # Without category filter in Hanoi (1000m): sorted strictly by distance
    res_hanoi = get_nearby_places_for_hotel(
        hotel_id=HANOI_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category=None,
        radius_m=1000,
    )
    validator.validate(res_hanoi)
    assert [p["provider_id"] for p in res_hanoi["data"]] == ["seed-hn-001", "seed-hn-004", "seed-hn-002"]

    # Hanoi transport within max 5000m includes Ga Ha Noi (~1238m) and excludes Noi Bai (~21.7km)
    res_hn_transport = get_nearby_places_for_hotel(
        hotel_id=HANOI_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category="transport",
        radius_m=5000,
    )
    validator.validate(res_hn_transport)
    assert [p["provider_id"] for p in res_hn_transport["data"]] == ["seed-hn-006"]


def test_seed_provider_explicit_missing_path_raises_unavailable(tmp_path):
    missing = tmp_path / "does-not-exist.json"
    provider = SeedPlacesProvider(seed_path=missing)
    with pytest.raises(PlacesProviderUnavailableError):
        provider.search_nearby(16.0614, 108.2240, 1000, "food")


# ---------------------------------------------------------------------------
# 2. Live Provider Fallback, Empty Result & Normalization tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        PlacesProviderTimeoutError("timeout"),
        PlacesProviderRateLimitError("rate limit"),
        PlacesProviderUnavailableError("upstream 503"),
        PlacesProviderResponseError("invalid json"),
    ],
)
def test_live_provider_error_falls_back_to_seed(error, caplog):
    hotel_client = StubHotelClient()
    live_provider = FakeLivePlacesProvider(error=error)
    seed_provider = SeedPlacesProvider()
    validator = _load_nearby_response_validator()

    with caplog.at_level(logging.WARNING):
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
    assert result["data"][0]["source"] == "seed"
    assert result["data"][0]["is_fallback"] is True
    assert any("places_provider_fallback" in rec.message for rec in caplog.records)


@pytest.mark.parametrize(
    "bad_places",
    [
        [{"name": "Missing ID", "category": "food", "latitude": 16.062, "longitude": 108.225}],
        [{"provider_id": "osm-node-1", "category": "food", "latitude": 16.062, "longitude": 108.225}],
        [{"provider_id": "osm-node-1", "name": "Bad Lat", "category": "food", "latitude": float("nan"), "longitude": 108.225}],
        [{"provider_id": "osm-node-1", "name": "Bool Lat", "category": "food", "latitude": True, "longitude": 108.225}],
        [{"provider_id": "osm-node-1", "name": "Bad Cat", "category": "unknown", "latitude": 16.062, "longitude": 108.225}],
    ],
)
def test_live_provider_malformed_item_falls_back_to_seed(bad_places):
    hotel_client = StubHotelClient()
    live_provider = FakeLivePlacesProvider(places=bad_places)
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
    assert [p["provider_id"] for p in result["data"]] == ["seed-dn-004"]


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


def test_live_provider_enforces_geo_category_radius_dedup_and_strips_extra_fields():
    hotel_client = StubHotelClient()
    live_provider = FakeLivePlacesProvider(
        places=[
            {
                "provider_id": "osm-node-far",
                "name": "Far Restaurant",
                "category": "food",
                "latitude": 16.100,
                "longitude": 108.225,
            },
            {
                "provider_id": "osm-node-wrong-cat",
                "name": "Nearby Museum",
                "category": "entertainment",
                "latitude": 16.0615,
                "longitude": 108.2241,
            },
            {
                "provider_id": "osm-node-123",
                "name": "Bún chả cá Đà Nẵng",
                "category": "food",
                "latitude": 16.0620,
                "longitude": 108.2250,
                "address": "109 Nguyễn Chí Thanh, Đà Nẵng",
                "extra_raw_tag": "ignored",
            },
            {
                "provider_id": "osm-node-123",
                "name": "Bún chả cá Đà Nẵng duplicate",
                "category": "food",
                "latitude": 16.0640,
                "longitude": 108.2250,
            },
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
    assert [p["provider_id"] for p in result["data"]] == ["osm-node-123"]
    assert "extra_raw_tag" not in result["data"][0]
    assert result["data"][0]["source"] == "osm"
    assert result["data"][0]["is_fallback"] is False
    assert "cách khách sạn khoảng" in result["data"][0]["explanation"].lower()


# ---------------------------------------------------------------------------
# 3. FR-PLACE-04 & T-AI-12: Grounded Ranking / Explanation & Anti-Hallucination
# ---------------------------------------------------------------------------


def test_fr_place_04_explainer_ranks_and_explains_within_provider_whitelist():
    hotel_client = StubHotelClient()
    seed_provider = SeedPlacesProvider()
    explainer = FakeExplainer(
        response={
            "items": [
                {
                    "provider_id": "seed-dn-005",
                    "explanation": "Chợ Cồn thuộc nhóm ăn uống, cách khách sạn khoảng 1,3 km tại 290 Hùng Vương, Hải Châu, Đà Nẵng.",
                },
                {
                    "provider_id": "seed-dn-004",
                    "explanation": "Địa điểm ăn uống cách khách sạn khoảng 720 m (119 Trần Phú, Hải Châu, Đà Nẵng).",
                },
            ]
        }
    )
    validator = _load_nearby_response_validator()

    result = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category="food",
        radius_m=1500,
        explainer=explainer,
    )
    validator.validate(result)
    assert [p["provider_id"] for p in result["data"]] == ["seed-dn-005", "seed-dn-004"]
    assert (
        result["data"][0]["explanation"]
        == "Chợ Cồn thuộc nhóm ăn uống, cách khách sạn khoảng 1,3 km tại 290 Hùng Vương, Hải Châu, Đà Nẵng."
    )
    assert result["data"][0]["name"] == "Chợ Cồn"
    assert result["data"][0]["latitude"] == pytest.approx(16.0681)
    assert result["data"][0]["longitude"] == pytest.approx(108.2139)


def test_fr_place_04_t_ai_12_drops_hallucinated_ids_and_blocks_field_tampering(caplog):
    candidates = [
        {
            "provider_id": "osm-node-10",
            "name": "Quán Mì Quảng Thật",
            "category": "food",
            "latitude": 16.0620,
            "longitude": 108.2245,
            "address": "10 Bạch Đằng, Đà Nẵng",
            "source": "osm",
            "is_fallback": False,
            "explanation": "Cách khách sạn khoảng 90 m (10 Bạch Đằng, Đà Nẵng).",
        },
        {
            "provider_id": "osm-node-20",
            "name": "Cà Phê Ven Sông",
            "category": "food",
            "latitude": 16.0630,
            "longitude": 108.2250,
            "source": "osm",
            "is_fallback": False,
            "explanation": "Cách khách sạn khoảng 210 m.",
        },
    ]
    adversarial_explainer = FakeExplainer(
        response={
            "items": [
                {
                    "provider_id": "hallucinated-place-999",
                    "name": "Nhà hàng bịa đặt",
                    "category": "food",
                    "latitude": 16.0615,
                    "longitude": 108.2241,
                    "explanation": "Địa điểm không có trong provider.",
                },
                {
                    "provider_id": "osm-node-20",
                    "name": "TAMPERED NAME",
                    "category": "entertainment",
                    "latitude": 0.0,
                    "longitude": 0.0,
                    "address": "TAMPERED ADDRESS",
                    "source": "google",
                    "is_fallback": True,
                    "explanation": "Quán cà phê cách khách sạn khoảng 210 m.",
                },
            ]
        }
    )

    with caplog.at_level(logging.WARNING):
        ranked = rank_and_explain_places(candidates, explainer=adversarial_explainer, preference="food")

    assert [p["provider_id"] for p in ranked] == ["osm-node-20", "osm-node-10"]
    assert {p["provider_id"] for p in ranked} <= {c["provider_id"] for c in candidates}
    # Provider fields remain immutable despite adversarial explainer output
    first = ranked[0]
    assert first["name"] == "Cà Phê Ven Sông"
    assert first["category"] == "food"
    assert first["latitude"] == 16.0630
    assert first["longitude"] == 108.2250
    assert "address" not in first
    assert first["source"] == "osm"
    assert first["is_fallback"] is False
    assert first["explanation"] == "Quán cà phê cách khách sạn khoảng 210 m."
    assert any("places_explainer_dropped_unknown_ids" in rec.message for rec in caplog.records)


@pytest.mark.parametrize(
    "explainer",
    [
        FakeExplainer(error=AIProviderTimeoutError("gemini timeout")),
        FakeExplainer(error=RuntimeError("unexpected")),
        FakeExplainer(response={"bad": "shape"}),
        FakeExplainer(response={"items": [{"provider_id": "fake-only", "explanation": "nope"}]}),
    ],
)
def test_fr_place_04_explainer_failure_or_ungrounded_preserves_provider_candidates(explainer):
    hotel_client = StubHotelClient()
    seed_provider = SeedPlacesProvider()
    validator = _load_nearby_response_validator()

    result = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=seed_provider,
        category="food",
        radius_m=1500,
        explainer=explainer,
    )
    validator.validate(result)
    assert [p["provider_id"] for p in result["data"]] == ["seed-dn-004", "seed-dn-005"]
    assert all("cách khách sạn khoảng" in p["explanation"].lower() for p in result["data"])


@pytest.mark.parametrize(
    ("unverified_text", "expected_reason"),
    [
        ("Đánh giá 4.9 sao, cách khách sạn khoảng 720 m.", "unverified_number"),
        ("Mở cửa 24/7, cách khách sạn khoảng 720 m.", "unverified_number"),
        ("Giá từ 50000 đồng, cách khách sạn khoảng 720 m.", "unverified_number"),
        ("Cách khách sạn khoảng 50 m (119 Trần Phú, Hải Châu, Đà Nẵng).", "missing_verified_distance"),
        ("Địa điểm ăn uống nổi tiếng với nhiều đặc sản ngon, cách khách sạn khoảng 720 m.", "unverified_claim"),
        ("Có wifi miễn phí và chỗ đỗ xe, cách khách sạn khoảng 720 m.", "unverified_claim"),
        ("Mở cửa cả ngày, phục vụ nhiệt tình, cách khách sạn khoảng 720 m.", "unverified_claim"),
        ("Xem thêm https://example.com, cách khách sạn khoảng 720 m.", "markup_or_link"),
        ("Địa điểm **ăn uống** cách khách sạn khoảng 720 m.", "markup_or_link"),
    ],
)
def test_fr_place_04_rejects_unverified_claims_in_explanations(unverified_text, expected_reason, caplog):
    candidate = {
        "provider_id": "seed-dn-004",
        "name": "Chợ Hàn",
        "category": "food",
        "latitude": 16.0679,
        "longitude": 108.2242,
        "address": "119 Trần Phú, Hải Châu, Đà Nẵng",
        "source": "seed",
        "is_fallback": True,
        "explanation": "Địa điểm ăn uống cách khách sạn khoảng 720 m (119 Trần Phú, Hải Châu, Đà Nẵng).",
    }
    verified, reason = verify_grounded_explanation(unverified_text, candidate, expected_distance_text="720 m")
    assert verified is None
    assert reason == expected_reason

    explainer = FakeExplainer(
        response={"items": [{"provider_id": "seed-dn-004", "explanation": unverified_text}]}
    )
    with caplog.at_level(logging.WARNING):
        ranked = rank_and_explain_places([candidate], explainer=explainer, preference="food")

    assert ranked[0]["explanation"] == candidate["explanation"]
    assert any("places_explainer_rejected_unverified_explanation" in rec.message for rec in caplog.records)


def test_fr_place_04_blocks_invented_address_when_provider_has_no_address():
    candidate_no_addr = {
        "provider_id": "osm-node-55",
        "name": "Quán Cà Phê Ven Sông",
        "category": "food",
        "latitude": 16.0630,
        "longitude": 108.2250,
        "source": "osm",
        "is_fallback": False,
        "explanation": "Địa điểm ăn uống cách khách sạn khoảng 210 m.",
    }
    verified_street, reason_street = verify_grounded_explanation(
        "Địa điểm ăn uống cách khách sạn khoảng 210 m tại đường Bạch Đằng.",
        candidate_no_addr,
        expected_distance_text="210 m",
    )
    assert verified_street is None
    assert reason_street == "unverified_address"

    # Addresses containing legitimate digits/street words from verified provider data are accepted
    candidate_with_numeric_addr = {
        "provider_id": "seed-dn-002",
        "name": "Bảo tàng Điêu khắc Chăm",
        "category": "entertainment",
        "latitude": 16.0604,
        "longitude": 108.2236,
        "address": "02 đường 2 Tháng 9, Hải Châu, Đà Nẵng",
        "source": "seed",
        "is_fallback": True,
        "explanation": "Địa điểm giải trí cách khách sạn khoảng 120 m (02 đường 2 Tháng 9, Hải Châu, Đà Nẵng).",
    }
    verified_ok, reason_ok = verify_grounded_explanation(
        "Địa điểm giải trí cách khách sạn khoảng 120 m (02 đường 2 Tháng 9, Hải Châu, Đà Nẵng).",
        candidate_with_numeric_addr,
        expected_distance_text="120 m",
    )
    assert reason_ok is None
    assert verified_ok is not None


def test_provider_unverified_raw_explanation_is_replaced_with_grounded_explanation():
    hotel_client = StubHotelClient()
    live_provider = FakeLivePlacesProvider(
        places=[
            {
                "provider_id": "osm-node-unverified",
                "name": "Quán Bún Bò",
                "category": "food",
                "latitude": 16.0620,
                "longitude": 108.2245,
                "address": "15 Lê Duẩn, Đà Nẵng",
                "explanation": "Đánh giá 5 sao, mở cửa 24/7, món ăn cực ngon!",
            }
        ]
    )
    validator = _load_nearby_response_validator()
    result = get_nearby_places_for_hotel(
        hotel_id=DANANG_HOTEL_ID,
        hotel_client=hotel_client,
        places_provider=live_provider,
        category="food",
        radius_m=1000,
    )
    validator.validate(result)
    assert result["data"][0]["explanation"] == "Địa điểm ăn uống cách khách sạn khoảng 90 m (15 Lê Duẩn, Đà Nẵng)."


def test_fake_places_explainer_ranks_and_handles_simulated_errors():
    candidates = [
        {
            "provider_id": "seed-hn-001",
            "name": "Hồ Hoàn Kiếm",
            "category": "entertainment",
            "address": "Hoàn Kiếm, Hà Nội",
            "explanation": "Cách khách sạn khoảng 20 m (Hoàn Kiếm, Hà Nội).",
        },
        {
            "provider_id": "seed-hn-004",
            "name": "Phố Tạ Hiện",
            "category": "food",
            "address": "Tạ Hiện, Hoàn Kiếm, Hà Nội",
            "explanation": "Cách khách sạn khoảng 710 m (Tạ Hiện, Hoàn Kiếm, Hà Nội).",
        },
    ]
    explainer = FakePlacesExplainer()
    output = explainer.explain_places(candidates, preference="food")
    assert [item["provider_id"] for item in output["items"]] == ["seed-hn-004", "seed-hn-001"]
    assert output["items"][0]["explanation"] == "Địa điểm ăn uống cách khách sạn khoảng 710 m (Tạ Hiện, Hoàn Kiếm, Hà Nội)."

    for mode, expected_exc in (
        ("timeout", AIProviderTimeoutError),
        ("rate_limit", AIProviderRateLimitError),
        ("unavailable", AIProviderUnavailableError),
        ("bad_response", AIProviderResponseError),
    ):
        with pytest.raises(expected_exc):
            FakePlacesExplainer(simulate_error=mode).explain_places(candidates)


def test_live_places_explainer_parses_gemini_json_and_maps_errors(monkeypatch):
    candidates = [
        {
            "provider_id": "seed-dn-004",
            "name": "Chợ Hàn",
            "category": "food",
            "address": "119 Trần Phú, Hải Châu, Đà Nẵng",
            "explanation": "Địa điểm ăn uống cách khách sạn khoảng 720 m (119 Trần Phú, Hải Châu, Đà Nẵng).",
        }
    ]
    gemini_response = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": '```json\n{"items": [{"provider_id": "seed-dn-004", "explanation": "Địa điểm ăn uống cách khách sạn khoảng 720 m (119 Trần Phú, Hải Châu, Đà Nẵng)."}]}\n```'
                        }
                    ]
                }
            }
        ]
    }
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=None: _FakeHttpResponse(json.dumps(gemini_response).encode("utf-8")),
    )
    explainer = LivePlacesExplainer(api_key="test-key", model="gemini-3.5-flash", timeout_seconds=5.0)
    parsed = explainer.explain_places(candidates, preference="food")
    assert parsed["items"][0]["provider_id"] == "seed-dn-004"

    # Missing API key
    with pytest.raises(AIProviderUnavailableError):
        LivePlacesExplainer(api_key="", timeout_seconds=5.0).explain_places(candidates)

    # Error mappings
    for side_effect, expected_exc in (
        (urllib.error.HTTPError("https://gemini.test", 429, "Too Many", {}, io.BytesIO(b"")), AIProviderRateLimitError),
        (urllib.error.HTTPError("https://gemini.test", 503, "Down", {}, io.BytesIO(b"")), AIProviderUnavailableError),
        (urllib.error.HTTPError("https://gemini.test", 504, "Timeout", {}, io.BytesIO(b"")), AIProviderTimeoutError),
        (socket.timeout("timed out"), AIProviderTimeoutError),
        (urllib.error.URLError("dns"), AIProviderUnavailableError),
        (OSError("reset"), AIProviderUnavailableError),
    ):
        def _raise(req, timeout=None, err=side_effect):
            raise err

        monkeypatch.setattr("urllib.request.urlopen", _raise)
        with pytest.raises(expected_exc):
            explainer.explain_places(candidates)

    # Malformed JSON
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: _FakeHttpResponse(b"not-json"))
    with pytest.raises(AIProviderResponseError):
        explainer.explain_places(candidates)


# ---------------------------------------------------------------------------
# 3b. Finite Positive Timeout Validation (NaN, Infinity, <= 0, bool, non-numeric)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "invalid_timeout",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        "nan",
        "NaN",
        "inf",
        "+inf",
        "-inf",
        "Infinity",
        "-Infinity",
        0,
        0.0,
        "0",
        -1,
        "-5.5",
        True,
        False,
        None,
        "",
        "   ",
        "abc",
    ],
)
def test_timeout_validation_rejects_nan_infinity_and_non_positive(invalid_timeout):
    with pytest.raises(ValueError):
        validate_timeout_seconds(invalid_timeout, name="TIMEOUT")

    with pytest.raises(PlacesProviderUnavailableError):
        OsmPlacesProvider(endpoint="https://overpass.example.test/api/interpreter", timeout_seconds=invalid_timeout)

    with pytest.raises(AIProviderUnavailableError):
        LivePlacesExplainer(api_key="test-key", timeout_seconds=invalid_timeout)

    with pytest.raises(ValueError):
        HttpHotelClient(base_url="http://hotel-service:8000", timeout_seconds=invalid_timeout)


# ---------------------------------------------------------------------------
# 4. OsmPlacesProvider adapter tests (mocked Overpass HTTP)
# ---------------------------------------------------------------------------


def test_osm_provider_parses_nodes_filters_radius_and_maps_categories(monkeypatch):
    captured_queries = []
    overpass_payload = {
        "elements": [
            {
                "type": "node",
                "id": 1001,
                "lat": 16.0620,
                "lon": 108.2245,
                "tags": {
                    "name": "Quán Phở Sông Hàn",
                    "amenity": "restaurant",
                    "addr:housenumber": "12",
                    "addr:street": "Bạch Đằng",
                    "addr:city": "Đà Nẵng",
                },
            },
            {
                "type": "node",
                "id": 1001,
                "lat": 16.0620,
                "lon": 108.2245,
                "tags": {"name": "Duplicate Node", "amenity": "restaurant"},
            },
            {
                "type": "node",
                "id": 1002,
                "lat": 16.0615,
                "lon": 108.2241,
                "tags": {"amenity": "cafe"},  # Missing name -> skipped
            },
            {
                "type": "node",
                "id": 1003,
                "lat": 16.0618,
                "lon": 108.2242,
                "tags": {"name": "Bảo tàng Mini", "tourism": "museum"},
            },
            {
                "type": "node",
                "id": 1004,
                "lat": 16.2000,
                "lon": 108.2242,
                "tags": {"name": "Far Cafe", "amenity": "cafe"},  # Out of radius -> skipped
            },
        ]
    }

    def fake_urlopen(request, timeout=None):
        captured_queries.append(request.data.decode("utf-8"))
        return _FakeHttpResponse(json.dumps(overpass_payload).encode("utf-8"))

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    provider = OsmPlacesProvider(endpoint="https://overpass.example.test/api/interpreter", timeout_seconds=4.0)
    places = provider.search_nearby(16.0614, 108.2240, 1000, category=None)

    assert len(captured_queries) == 1
    assert "%22name%22" in captured_queries[0] or '["name"]' in captured_queries[0]
    assert [p["provider_id"] for p in places] == ["osm-node-1003", "osm-node-1001"]
    assert places[0]["category"] == "entertainment"
    assert places[1]["category"] == "food"
    assert places[1]["address"] == "12, Bạch Đằng, Đà Nẵng"
    assert all(p["source"] == "osm" and p["is_fallback"] is False for p in places)


@pytest.mark.parametrize(
    ("side_effect", "expected_exc"),
    [
        (
            urllib.error.HTTPError("https://overpass.test", 429, "Too Many Requests", {}, io.BytesIO(b"")),
            PlacesProviderRateLimitError,
        ),
        (
            urllib.error.HTTPError("https://overpass.test", 504, "Gateway Timeout", {}, io.BytesIO(b"")),
            PlacesProviderTimeoutError,
        ),
        (
            urllib.error.HTTPError("https://overpass.test", 503, "Service Unavailable", {}, io.BytesIO(b"")),
            PlacesProviderUnavailableError,
        ),
        (socket.timeout("timed out"), PlacesProviderTimeoutError),
        (urllib.error.URLError(socket.timeout("timed out")), PlacesProviderTimeoutError),
        (urllib.error.URLError("dns failure"), PlacesProviderUnavailableError),
        (http.client.RemoteDisconnected("closed"), PlacesProviderUnavailableError),
        (OSError("connection reset"), PlacesProviderUnavailableError),
    ],
)
def test_osm_provider_maps_http_and_network_errors(monkeypatch, side_effect, expected_exc):
    def fake_urlopen(request, timeout=None):
        raise side_effect

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    provider = OsmPlacesProvider(endpoint="https://overpass.example.test/api/interpreter", timeout_seconds=2.0)
    with pytest.raises(expected_exc):
        provider.search_nearby(16.0614, 108.2240, 1000, category="food")


def test_osm_provider_rejects_malformed_json(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: _FakeHttpResponse(b"<html>bad</html>"))
    provider = OsmPlacesProvider(endpoint="https://overpass.example.test/api/interpreter", timeout_seconds=2.0)
    with pytest.raises(PlacesProviderResponseError):
        provider.search_nearby(16.0614, 108.2240, 1000, category="food")


def test_osm_provider_rejects_invalid_endpoint():
    with pytest.raises(PlacesProviderUnavailableError):
        OsmPlacesProvider(endpoint="ftp://invalid-endpoint")


# ---------------------------------------------------------------------------
# 5. HttpHotelClient.get_hotel tests
# ---------------------------------------------------------------------------


def test_http_hotel_client_get_hotel_200_404_503(monkeypatch):
    client = HttpHotelClient(base_url="http://hotel-service:8000", timeout_seconds=2.0)

    # 200 valid hotel
    valid_hotel = {
        "id": DANANG_HOTEL_ID,
        "name": "HotelGenie Đà Nẵng Demo",
        "city": "Đà Nẵng",
        "address": "Hải Châu, Đà Nẵng",
        "latitude": 16.0614,
        "longitude": 108.2240,
    }
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=None: _FakeHttpResponse(json.dumps(valid_hotel).encode("utf-8")),
    )
    assert client.get_hotel(DANANG_HOTEL_ID)["id"] == DANANG_HOTEL_ID

    # 404 NOT_FOUND Problem+JSON
    not_found_body = json.dumps({"code": "NOT_FOUND", "status": 404}).encode("utf-8")

    def raise_404(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(not_found_body))

    monkeypatch.setattr("urllib.request.urlopen", raise_404)
    with pytest.raises(InputError) as exc_404:
        client.get_hotel(MISSING_HOTEL_ID)
    assert exc_404.value.status == 404
    assert exc_404.value.code == "NOT_FOUND"

    # 503 network error
    def raise_net_error(req, timeout=None):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr("urllib.request.urlopen", raise_net_error)
    with pytest.raises(InputError) as exc_503:
        client.get_hotel(DANANG_HOTEL_ID)
    assert exc_503.value.status == 503
    assert exc_503.value.code == "DEPENDENCY_UNAVAILABLE"


# ---------------------------------------------------------------------------
# 6. Service-level input validation tests
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 7. Flask HTTP API & OpenAPI Contract Parity tests (200 / 400 / 404 / 429 / 503 / fallback)
# ---------------------------------------------------------------------------


def test_http_api_200_seed_and_live_and_empty_live():
    validator = _load_nearby_response_validator()

    # 200 Seed mode
    app_seed = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        config={"PLACES_PROVIDER": "seed"},
    )
    res_seed = app_seed.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1500")
    assert res_seed.status_code == 200
    assert res_seed.headers["X-Request-ID"]
    body_seed = res_seed.get_json()
    validator.validate(body_seed)
    assert body_seed["source"] == "seed"
    assert body_seed["is_fallback"] is True
    assert [p["provider_id"] for p in body_seed["data"]] == ["seed-dn-004", "seed-dn-005"]

    # 200 Live OSM non-empty
    live_provider = FakeLivePlacesProvider(
        places=[
            {
                "provider_id": "osm-node-777",
                "name": "Bánh mì Phượng Demo",
                "category": "food",
                "latitude": 16.0621,
                "longitude": 108.2248,
                "address": "Hải Châu, Đà Nẵng",
            }
        ]
    )
    app_live = _create_nearby_test_app(hotel_client=StubHotelClient(), places_provider=live_provider)
    res_live = app_live.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1000")
    assert res_live.status_code == 200
    body_live = res_live.get_json()
    validator.validate(body_live)
    assert body_live["source"] == "osm"
    assert body_live["is_fallback"] is False
    assert [p["provider_id"] for p in body_live["data"]] == ["osm-node-777"]

    # 200 Live OSM empty -> stays source=osm, is_fallback=false
    app_empty = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        places_provider=FakeLivePlacesProvider(places=[]),
    )
    res_empty = app_empty.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=transport&radius_m=500")
    assert res_empty.status_code == 200
    body_empty = res_empty.get_json()
    validator.validate(body_empty)
    assert body_empty == {"data": [], "source": "osm", "is_fallback": False}


@pytest.mark.parametrize(
    "error",
    [
        PlacesProviderTimeoutError("timeout"),
        PlacesProviderRateLimitError("quota exceeded"),
        PlacesProviderUnavailableError("http 503"),
    ],
)
def test_http_api_200_live_failure_falls_back_to_seed(error):
    validator = _load_nearby_response_validator()
    app = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        places_provider=FakeLivePlacesProvider(error=error),
    )
    res = app.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1000")
    assert res.status_code == 200
    assert res.headers["X-Request-ID"]
    body = res.get_json()
    validator.validate(body)
    assert body["source"] == "seed"
    assert body["is_fallback"] is True
    assert [p["provider_id"] for p in body["data"]] == ["seed-dn-004"]
    assert all(p["source"] == "seed" and p["is_fallback"] is True for p in body["data"])


def test_http_api_200_unconfigured_google_provider_falls_back_to_seed():
    validator = _load_nearby_response_validator()
    app = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        config={"PLACES_PROVIDER": "google"},
    )
    res = app.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1000")
    assert res.status_code == 200
    body = res.get_json()
    validator.validate(body)
    assert body["source"] == "seed"
    assert body["is_fallback"] is True


@pytest.mark.parametrize(
    "query",
    [
        "?category=shopping",
        "?category=",
        "?radius_m=99",
        "?radius_m=5001",
        "?radius_m=abc",
        "?unknown=1",
        "?category=food&category=transport",
    ],
)
def test_http_api_400_invalid_query_parameters(query):
    app = _create_nearby_test_app(hotel_client=StubHotelClient(), config={"PLACES_PROVIDER": "seed"})
    res = app.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places{query}")
    _assert_problem_response(res, 400, "INVALID_REQUEST")


def test_http_api_400_hotel_missing_coordinates():
    app = _create_nearby_test_app(hotel_client=StubHotelClient(), config={"PLACES_PROVIDER": "seed"})
    res = app.test_client().get(f"/api/v1/hotels/{BAD_COORDS_HOTEL_ID}/nearby-places")
    _assert_problem_response(res, 400, "INVALID_REQUEST")


@pytest.mark.parametrize("hotel_id", ["not-a-uuid", MISSING_HOTEL_ID])
def test_http_api_404_missing_or_invalid_hotel_id(hotel_id):
    app = _create_nearby_test_app(hotel_client=StubHotelClient(), config={"PLACES_PROVIDER": "seed"})
    res = app.test_client().get(f"/api/v1/hotels/{hotel_id}/nearby-places")
    _assert_problem_response(res, 404, "NOT_FOUND")


def test_http_api_429_when_rate_limited_without_fallback():
    app = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        places_provider=FakeLivePlacesProvider(error=PlacesProviderRateLimitError("quota")),
        fallback_provider=None,
    )
    res = app.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places")
    _assert_problem_response(res, 429, "AI_RATE_LIMITED")
    assert res.headers["Retry-After"] == "5"


def test_http_api_503_when_hotel_or_seed_unavailable(tmp_path):
    # Hotel service down -> 503
    app_hotel_down = _create_nearby_test_app(
        hotel_client=StubHotelClient(fail_unavailable=True),
        config={"PLACES_PROVIDER": "seed"},
    )
    res_hotel = app_hotel_down.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places")
    _assert_problem_response(res_hotel, 503, "DEPENDENCY_UNAVAILABLE")

    # Missing seed file -> 503
    app_no_seed = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        config={"PLACES_PROVIDER": "seed", "PLACES_SEED_PATH": str(tmp_path / "missing.json")},
    )
    res_seed = app_no_seed.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places")
    _assert_problem_response(res_seed, 503, "DEPENDENCY_UNAVAILABLE")


def test_openapi_nearby_example_matches_nearby_response_schema():
    spec = yaml.safe_load((ROOT / "docs" / "contracts" / "openapi-public.yaml").read_text(encoding="utf-8"))
    example = (
        spec["paths"]["/api/v1/hotels/{hotel_id}/nearby-places"]["get"]["responses"]["200"]["content"][
            "application/json"
        ]["example"]
    )
    validator = _load_nearby_response_validator()
    validator.validate(example)


def test_nearby_contract_example_files_match_openapi_schemas():
    examples_dir = ROOT / "docs" / "contracts" / "examples"
    nearby_validator = _load_nearby_response_validator()
    problem_validator = _load_problem_validator()

    for filename in (
        "nearby-places-live.response.json",
        "nearby-places-empty-live.response.json",
        "nearby-places-fallback.response.json",
    ):
        payload = json.loads((examples_dir / filename).read_text(encoding="utf-8"))
        nearby_validator.validate(payload)

    for filename in (
        "nearby-places-error-400.problem.json",
        "nearby-places-error-404.problem.json",
    ):
        payload = json.loads((examples_dir / filename).read_text(encoding="utf-8"))
        problem_validator.validate(payload)


def test_http_api_default_stack_runs_ai_explainer_automatically(caplog):
    """Verify FR-PLACE-04 AI explainer is wired in the default stack without manual injection."""
    validator = _load_nearby_response_validator()
    app = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        config={"PLACES_PROVIDER": "seed", "AI_PROVIDER": "fake"},
    )
    with caplog.at_level(logging.INFO):
        res = app.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1500")
    assert res.status_code == 200
    body = res.get_json()
    validator.validate(body)
    assert [p["provider_id"] for p in body["data"]] == ["seed-dn-004", "seed-dn-005"]
    assert body["data"][0]["explanation"] == "Địa điểm ăn uống cách khách sạn khoảng 720 m (119 Trần Phú, Hải Châu, Đà Nẵng)."
    assert any('"explainer": "FakePlacesExplainer"' in rec.message for rec in caplog.records)


@pytest.mark.parametrize("bad_timeout", ["nan", "NaN", "inf", "Infinity", "-Infinity", float("nan"), float("inf"), "0", "-2"])
def test_http_api_rejects_non_finite_or_non_positive_places_timeout(bad_timeout):
    # With fallback enabled -> gracefully degrades to seed instead of hanging/crashing
    validator = _load_nearby_response_validator()
    app_fallback = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        config={"PLACES_PROVIDER": "osm", "PLACES_TIMEOUT_SECONDS": bad_timeout},
    )
    res_fb = app_fallback.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1000")
    assert res_fb.status_code == 200
    body = res_fb.get_json()
    validator.validate(body)
    assert body["source"] == "seed"
    assert body["is_fallback"] is True

    # With fallback disabled -> returns 503 Problem+JSON
    app_no_fb = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        fallback_provider=None,
        config={"PLACES_PROVIDER": "osm", "PLACES_TIMEOUT_SECONDS": bad_timeout},
    )
    res_503 = app_no_fb.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1000")
    _assert_problem_response(res_503, 503, "DEPENDENCY_UNAVAILABLE")


@pytest.mark.parametrize("bad_ai_timeout", ["nan", "Infinity", "-Infinity", "0", "-5"])
def test_http_api_gemini_explainer_invalid_timeout_falls_back_to_fake_explainer(bad_ai_timeout, caplog):
    validator = _load_nearby_response_validator()
    app = _create_nearby_test_app(
        hotel_client=StubHotelClient(),
        config={
            "PLACES_PROVIDER": "seed",
            "AI_PROVIDER": "gemini",
            "GEMINI_API_KEY": "demo-key",
            "AI_REQUEST_TIMEOUT_SECONDS": bad_ai_timeout,
        },
    )
    with caplog.at_level(logging.WARNING):
        res = app.test_client().get(f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1000")
    assert res.status_code == 200
    body = res.get_json()
    validator.validate(body)
    assert any("places_explainer_init_fallback" in rec.message for rec in caplog.records)
