"""Verify the Geo demo through its local preview proxy."""
import argparse
import json
from math import asin, cos, radians, sin, sqrt
from urllib.parse import urlencode
from urllib.request import urlopen

from geodata import DATA


def distance_m(first, second):
    lat1, lon1, lat2, lon2 = map(radians, (*first, *second))
    a = sin((lat2 - lat1) / 2)**2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2)**2
    return 12_742_000 * asin(sqrt(a))


def get(base, path, **query):
    with urlopen(f"{base}{path}?{urlencode(query)}", timeout=12) as response:
        return json.load(response), response.headers


def verify(base):
    catalog = json.loads(DATA.read_text(encoding="utf-8"))
    expected = {h["id"]: h for h in catalog["hotels"]}
    places = {p["provider_id"]: p for p in catalog["places"]}
    coordinates = lambda row: (row["latitude"], row["longitude"])
    page, hotels = 1, []
    while True:
        result, _ = get(base, "/api/v1/hotels", city="Đà Nẵng", per_page=100, page=page)
        hotels.extend(result["data"])
        if len(hotels) >= result["pagination"]["total"]:
            break
        assert result["data"]
        page += 1
    assert len(hotels) == len(expected) and {h["id"] for h in hotels} == set(expected)
    for hotel in hotels:
        assert coordinates(hotel) == coordinates(expected[hotel["id"]])
    print(f"API hotel ID and coordinates matched: {len(hotels)}")
    for category in ("food", "transport", "entertainment"):
        for radius in (100, 1000, 5000):
            total = 0
            for hotel in hotels:
                result, headers = get(base, f"/api/v1/hotels/{hotel['id']}/nearby-places",
                                      category=category, radius_m=radius)
                assert headers["X-HotelGenie-Places-Origin"] == "osm_snapshot"
                assert result["source"] == "osm" and result["is_fallback"] is False
                for poi in result["data"]:
                    assert poi["category"] == category
                    assert coordinates(poi) == coordinates(places[poi["provider_id"]])
                    assert distance_m(coordinates(hotel), coordinates(poi)) <= radius + 0.1
                total += len(result["data"])
            assert total > 0 or radius == 100
            print(f"{category} radius={radius}m: {total} POI responses across {len(hotels)} hotels")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:18175")
    verify(parser.parse_args().base)
