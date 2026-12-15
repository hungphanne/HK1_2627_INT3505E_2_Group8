"""Acceptance against the isolated, imported Da Nang project with the fake adapter."""
from datetime import date, timedelta
import json
import math
from pathlib import Path
from uuid import uuid4

import pytest
from test_core_api import (BOOKINGS, PATCH, PROJECT, REGISTER, http, login,
                           new_account, verify_isolated_gateway)

pytestmark = pytest.mark.skipif(PROJECT != "hotelgenie-geo-recommendation",
                                reason="Requires isolated recommendation demo")
ROUTE = "/api/v1/ai/recommendations"


def test_catalog_and_booking():
    start = date.today() + timedelta(days=50)
    end = start + timedelta(days=2)
    prompt = f"Đà Nẵng, 2 người từ {start:%d/%m/%Y} đến {end:%d/%m/%Y} tối đa 1 triệu đồng gần cafe trong 500 m"
    def rooms():
        result = http("POST", ROUTE, body={"prompt": prompt})[1]
        assert result["availability_verified"]
        return {r["id"]: r for hotel in result["recommendations"] for r in hotel["rooms"]}
    before = rooms()
    assert before and all(r["price_per_night_vnd"] <= 1000000 for r in before.values())
    room = next(iter(before.values()))
    credentials = new_account()
    http("POST", REGISTER, 201, credentials)
    token = login(credentials)
    booking = dict(room_id=room["id"], check_in=start.isoformat(), check_out=end.isoformat(), guests=2)
    created = http("POST", BOOKINGS, 201, booking, token=token, key=str(uuid4()))[1]
    try:
        assert set(rooms()) == set(before) - {room["id"]}
    finally:
        http("PATCH", BOOKINGS + "/" + created["id"], body=PATCH, token=token)
    assert rooms() == before


def test_change_preferences_and_clarify():
    base = "Đà Nẵng, 2 người từ 10/01/2027 đến 12/01/2027 "
    for suffix, first in [("gần cafe", "Lagom Boutique Hotel"), ("gần nhà hàng", "Hanami Hotel DaNang"),
                          ("gần điểm tham quan", "Iris Hotel")]:
        result = http("POST", ROUTE, body={"prompt": base + suffix + " trong 500 m"})[1]
        assert result["recommendations"][0]["hotel"]["name"] == first
    assert http("POST", ROUTE, body={"prompt": "gần cafe"})[1]["needs_clarification"]
    assert http("POST", ROUTE, body={"prompt": base + "tối đa 1 đồng"})[1]["recommendations"] == []


def test_all_scores_against_snapshot():
    # Independent spherical law of cosines, using the raw dataset and actual catalog centers.
    data = json.loads((Path(__file__).resolve().parents[1] / "docs/data-design/danang_snapshot.json").read_text(encoding="utf-8"))
    prompt = "Đà Nẵng, 2 người từ 10/01/2027 đến 12/01/2027 ưu tiên công viên và nhà hàng trong 500 m"
    result = http("POST", ROUTE, body={"prompt": prompt})[1]
    expected_order = []
    assert len(result["recommendations"]) == len(data["hotels"])
    for row in result["recommendations"]:
        hotel = row["hotel"]
        phi = math.radians(hotel["latitude"])
        weighted = 0
        for kind, weight in [("park", 2), ("restaurant", 1)]:
            distances = []
            for poi in data["places"]:
                if poi["kind"] != kind:
                    continue
                theta = math.radians(poi["latitude"])
                delta = math.radians(hotel["longitude"] - poi["longitude"])
                cosine = math.sin(phi)*math.sin(theta) + math.cos(phi)*math.cos(theta)*math.cos(delta)
                distance = 6371000 * math.acos(max(-1, min(1, cosine)))
                if distance <= 500:
                    distances.append(distance)
            evidence = next(e for e in row["evidence"] if e["target"] == kind)
            assert len(distances) == evidence["count"]
            if distances:
                nearest = min(distances)
                assert evidence["nearest"]["distance_m"] == round(nearest)
                weighted += weight * (.4 * min(5, len(distances))/5 + .6 * (1-nearest/500))
        expected = 100 * weighted / 3
        assert row["score"] == round(expected, 2)
        expected_order.append((-expected, min(r["price_per_night_vnd"] for r in row["rooms"]), hotel["id"]))
    assert expected_order == sorted(expected_order)
