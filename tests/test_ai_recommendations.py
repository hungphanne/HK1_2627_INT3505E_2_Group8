import io
import json
import math
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest
from test_ai_search import ROOT, FakeGeminiAdapter, StubHotelClient, gemini_live
from app.services import recommendation_service as service
from app.ports import AIProviderResponseError, AIProviderUnavailableError, DependencyUnavailableError

SNAP = ROOT / "docs/data-design/danang_snapshot.json"
PROMPT = "Đà Nẵng, 2 người từ 10/01/2027 đến 12/01/2027"
FAKE = FakeGeminiAdapter()


@pytest.mark.parametrize("term,target", [
    ("cà phê", "cafe"), ("nhà hàng", "restaurant"), ("vui chơi về đêm", "nightlife"),
    ("điểm tham quan", "attraction"), ("công viên", "park"), ("giao thông công cộng", "transport"),
])
def test_vocabulary(term, target):
    raw = FAKE.parse_recommendation(PROMPT + " ưu tiên " + term + " trong 0,5 km", "2026-12-15")
    assert raw["preferences"] == [dict(target=target, priority="high")]
    assert raw["radius_m"] == 500


def test_clarification_and_unsupported():
    client = Mock()
    result = service.recommend("yên tĩnh, không thích bar", FAKE, client)
    assert result["preferences"] == [] and len(result["unresolved"]) == 2
    assert result["clarification_fields"] == ["city", "check_in", "check_out", "guests"]
    assert not result["availability_verified"] and not client.mock_calls


def test_availability_and_no_preference():
    client = StubHotelClient()
    result = service.recommend(PROMPT, FAKE, client)
    assert all(call[-1] == result["filters"] for call in client.called_with)
    assert result["availability_verified"] and result["recommendations"][0]["score"] is None
    client.rooms_by_hotel = {}
    assert service.recommend(PROMPT + " gần cafe", FAKE, client)["recommendations"] == []


@pytest.mark.parametrize("change", [{"active": False}, {"capacity": 1}, {"price_per_night_vnd": 1000001},
                                    {"hotel_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"}])
def test_reject_inconsistent_catalog(change):
    client = StubHotelClient()
    next(iter(client.rooms_by_hotel.values()))[0].update(change)
    with pytest.raises(DependencyUnavailableError):
        service.recommend(PROMPT + " tối đa 1 triệu đồng", FAKE, client)


def test_real_snapshot(monkeypatch):
    monkeypatch.setenv("PLACES_SNAPSHOT_PATH", str(SNAP))
    hotels = json.loads(SNAP.read_text(encoding="utf-8"))["hotels"][:2]
    rooms = {h["id"]: [dict(**r, hotel_id=h["id"], active=True) for r in h["rooms"]] for h in hotels}
    adapter = Mock(wraps=FAKE)
    rows = service.recommend(PROMPT + " cafe trong 500 m", adapter, StubHotelClient(hotels, rooms))["recommendations"]
    assert adapter.parse_recommendation.call_count == 1
    assert [(r["hotel"]["name"], r["score"], r["evidence"][0]["count"]) for r in rows] == [
        ("Hanami Hotel DaNang", 96.23, 75), ("Sunshine Hotel", 77.63, 10)]
    assert [r["evidence"][0]["nearest"]["distance_m"] for r in rows] == [31, 186]


def test_weight_and_boundary():
    h = dict(latitude=0, longitude=0)
    p = dict(name="P", provider_id="p", latitude=0, longitude=math.degrees(500 / 6371000))
    prefs = [dict(target="bar", priority="high"), dict(target="nightlife", priority="normal")]
    groups = {"bar": [p], "pub": []}
    # Use the actual floating point boundary; score at the boundary is pure density.
    radius = service.haversine_meters(0, 0, 0, p["longitude"])
    score, evidence, _ = service.score(h, prefs, groups, radius)
    assert [e["count"] for e in evidence] == [1, 0]
    assert score == pytest.approx(100 * (0.4 / 5) * 2 / 3)
    assert service.score(h, prefs, groups, radius - 1)[0] == 0
    assert service.score(h, prefs, groups, radius * 2)[0] == pytest.approx(100 * (.08 + .3) * 2 / 3)


def test_equal_price_and_score_order():
    client = StubHotelClient()
    h = client.hotels[0]
    other = {**h, "id": "00000000-0000-4000-8000-000000000000"}
    client.hotels.append(other)
    client.rooms_by_hotel[other["id"]] = [{**client.rooms_by_hotel[h["id"]][0], "hotel_id": other["id"]}]
    for _ in range(2):
        rows = service.recommend(PROMPT, FAKE, client)["recommendations"]
        assert [r["hotel"]["id"] for r in rows] == [other["id"], h["id"]]
        client.hotels.reverse()


@pytest.mark.parametrize("extra", [{"hotel_id": "fake"}, {"radius_m": True},
                                    {"unresolved": [{"text": "invented", "reason": "ambiguous"}]},
                                    {"preferences": [{"target": "park", "priority": "high", "count": 100}]}])
def test_reject_fabrication_before_catalog(extra):
    raw = FAKE.parse_recommendation(PROMPT, "2026-12-15")
    adapter, client = Mock(), Mock()
    adapter.parse_recommendation.return_value = {**raw, **extra}
    with pytest.raises(AIProviderResponseError):
        service.recommend(PROMPT, adapter, client)
    assert not client.mock_calls


@pytest.mark.parametrize("recover", [True, False])
def test_gemini_retry(monkeypatch, recover):
    raw = FAKE.parse_recommendation(PROMPT, "2026-12-15")
    response = io.BytesIO(json.dumps({"candidates":[{"content":{"parts":[{"text":json.dumps(raw)}]}}]}).encode())
    response.status = 200
    error = HTTPError("https://example.invalid", 503, "", {}, None)
    transport = Mock(side_effect=[error, response] if recover else [error] * 3)
    monkeypatch.setattr(gemini_live.urllib.request, "urlopen", transport)
    monkeypatch.setattr(gemini_live, "sleep", lambda _: None)
    adapter = gemini_live.LiveGeminiAdapter("test")
    if recover:
        assert adapter.parse_recommendation(PROMPT, "2026-12-15") == raw
    else:
        with pytest.raises(AIProviderUnavailableError):
            adapter.parse_recommendation(PROMPT, "2026-12-15")
    assert transport.call_count == (2 if recover else 3)



@pytest.mark.parametrize("term,kind", [("nhà hàng", "restaurant"), ("công viên", "park"),
                                       ("giao thông công cộng", "ferry_terminal"),
                                       ("điểm tham quan", "attraction"), ("vui chơi về đêm", "pub")])
def test_single_kind_at_center(term, kind):
    prompt = PROMPT + " gần " + term
    prefs = FAKE.parse_recommendation(prompt, "2026-12-15")["preferences"]
    center = dict(latitude=16, longitude=108)
    poi = dict(**center, provider_id="fixture", name="fixture")
    score, evidence, explanation = service.score(center, prefs, {kind: [poi]}, 1000)
    assert score == pytest.approx(68)
    assert evidence[0]["count"] == 1
    assert evidence[0]["nearest"]["distance_m"] == 0
    assert "đường chim bay" in explanation


def test_snapshot_cache_and_conflicts(tmp_path, monkeypatch):
    data = json.loads(SNAP.read_text(encoding="utf-8"))
    poi = data["places"][0]
    data["places"] = [poi, poi]
    path = tmp_path / "local.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("PLACES_SNAPSHOT_PATH", str(path))
    cached = service.snapshot()
    assert cached is service.snapshot()
    assert len(cached[1][poi["kind"]]) == 1
    path = tmp_path / "conflict.json"
    data["places"][1] = {**poi, "name": "conflict"}
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("PLACES_SNAPSHOT_PATH", str(path))
    with pytest.raises(DependencyUnavailableError):
        service.snapshot()


def test_paginate_without_repeating_rooms(monkeypatch):
    from app.clients.hotel_client import HttpHotelClient
    client = HttpHotelClient(paginate=True)
    page = dict(data=[{"id": "a"}], pagination={"total": 2})
    next_page = dict(data=[{"id": "b"}], pagination={"total": 2})
    fetch = Mock(side_effect=[page, next_page, page, page])
    monkeypatch.setattr(client, "_get_json", fetch)
    assert client._get_page("/hotels", {}) == [{"id": "a"}, {"id": "b"}]
    with pytest.raises(DependencyUnavailableError):
        client._get_page("/hotels", {})
