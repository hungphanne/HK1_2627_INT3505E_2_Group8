import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request

from ..ports import (
    PlacesProviderRateLimitError,
    PlacesProviderResponseError,
    PlacesProviderTimeoutError,
    PlacesProviderUnavailableError,
)
from .places_seed import format_distance_explanation, haversine_meters

_OVERPASS_FILTERS = {
    "food": [
        'node["amenity"~"^(restaurant|cafe|fast_food|food_court)$"]',
        'node["shop"="bakery"]',
    ],
    "transport": [
        'node["public_transport"="station"]',
        'node["railway"~"^(station|halt|tram_stop)$"]',
        'node["amenity"~"^(bus_station|ferry_terminal)$"]',
        'node["aeroway"="aerodrome"]',
    ],
    "entertainment": [
        'node["tourism"~"^(attraction|museum|gallery|theme_park|viewpoint)$"]',
        'node["leisure"~"^(park|water_park|amusement_arcade)$"]',
        'node["amenity"~"^(theatre|cinema|arts_centre)$"]',
    ],
}


def _classify_osm_tags(tags: dict) -> str | None:
    amenity = tags.get("amenity", "")
    if amenity in {"restaurant", "cafe", "fast_food", "food_court"} or tags.get("shop") == "bakery":
        return "food"
    if (
        tags.get("public_transport") == "station"
        or tags.get("railway") in {"station", "halt", "tram_stop"}
        or amenity in {"bus_station", "ferry_terminal"}
        or tags.get("aeroway") == "aerodrome"
    ):
        return "transport"
    if (
        tags.get("tourism") in {"attraction", "museum", "gallery", "theme_park", "viewpoint"}
        or tags.get("leisure") in {"park", "water_park", "amusement_arcade"}
        or amenity in {"theatre", "cinema", "arts_centre"}
    ):
        return "entertainment"
    return None


def _format_osm_address(tags: dict) -> str | None:
    parts = [
        tags.get("addr:housenumber"),
        tags.get("addr:street"),
        tags.get("addr:suburb") or tags.get("addr:quarter"),
        tags.get("addr:city") or tags.get("addr:province"),
    ]
    cleaned = [str(p).strip() for p in parts if isinstance(p, str) and p.strip()]
    return ", ".join(cleaned) if cleaned else None


class OsmPlacesProvider:
    """Live OpenStreetMap Overpass API adapter."""

    source = "osm"
    is_fallback = False

    def __init__(
        self,
        endpoint: str | None = None,
        timeout_seconds: float = 5.0,
        limit: int = 20,
    ):
        self.endpoint = (
            endpoint or os.getenv("OSM_OVERPASS_URL", "https://overpass-api.de/api/interpreter")
        ).strip()
        self.timeout_seconds = timeout_seconds
        self.limit = limit

    def search_nearby(
        self, lat: float, lon: float, radius_m: int, category: str | None = None
    ) -> list[dict]:
        categories = [category] if category else ["food", "transport", "entertainment"]
        clauses = []
        for cat in categories:
            for selector in _OVERPASS_FILTERS.get(cat, []):
                clauses.append(f"{selector}(around:{radius_m},{lat},{lon});")

        overpass_timeout = max(1, int(self.timeout_seconds))
        query = (
            f"[out:json][timeout:{overpass_timeout}];"
            f"({''.join(clauses)});"
            f"out body {self.limit * 2};"
        )
        body = urllib.parse.urlencode({"data": query}).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint,
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "HotelGenie-AI-Service/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read(1_048_576)
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise PlacesProviderRateLimitError("OSM Overpass API rate limit exceeded") from None
            if exc.code == 504:
                raise PlacesProviderTimeoutError("OSM Overpass API timed out") from None
            raise PlacesProviderUnavailableError(f"OSM Overpass API HTTP {exc.code}") from None
        except (TimeoutError, socket.timeout):
            raise PlacesProviderTimeoutError("OSM Overpass API request timed out") from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                raise PlacesProviderTimeoutError("OSM Overpass API request timed out") from None
            raise PlacesProviderUnavailableError("Unable to reach OSM Overpass API") from None

        try:
            payload = json.loads(raw.decode("utf-8"))
            elements = payload["elements"]
            if not isinstance(elements, list):
                raise TypeError("elements must be a list")
        except (KeyError, TypeError, ValueError):
            raise PlacesProviderResponseError("OSM Overpass API returned invalid JSON") from None

        matches: list[tuple[float, str, dict]] = []
        for elem in elements:
            if not isinstance(elem, dict):
                continue
            tags = elem.get("tags") or {}
            name = tags.get("name")
            p_lat = elem.get("lat")
            p_lon = elem.get("lon")
            elem_id = elem.get("id")
            if (
                not name
                or elem_id is None
                or not isinstance(p_lat, (int, float))
                or not isinstance(p_lon, (int, float))
            ):
                continue
            resolved_cat = category or _classify_osm_tags(tags)
            if resolved_cat is None:
                continue
            distance = haversine_meters(lat, lon, float(p_lat), float(p_lon))
            if distance > radius_m:
                continue
            address = _format_osm_address(tags)
            provider_id = f"osm-{elem.get('type', 'node')}-{elem_id}"
            item = {
                "provider_id": provider_id,
                "name": str(name),
                "category": resolved_cat,
                "latitude": float(p_lat),
                "longitude": float(p_lon),
                "source": self.source,
                "is_fallback": self.is_fallback,
                "explanation": format_distance_explanation(distance, address),
            }
            if address:
                item["address"] = address
            matches.append((distance, provider_id, item))

        matches.sort(key=lambda entry: (entry[0], entry[1]))
        return [entry[2] for entry in matches[: self.limit]]
