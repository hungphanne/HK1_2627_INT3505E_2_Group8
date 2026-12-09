import http.client
import json
import math
import os
import socket
import urllib.error
import urllib.parse
import urllib.request

from ..geo import format_distance_explanation, haversine_meters, validate_timeout_seconds
from ..ports import (
    PlacesProviderRateLimitError,
    PlacesProviderResponseError,
    PlacesProviderTimeoutError,
    PlacesProviderUnavailableError,
)

_OVERPASS_FILTERS = {
    "food": [
        'node["name"]["amenity"~"^(restaurant|cafe|fast_food|food_court)$"]',
        'node["name"]["shop"="bakery"]',
    ],
    "transport": [
        'node["name"]["public_transport"="station"]',
        'node["name"]["railway"~"^(station|halt|tram_stop)$"]',
        'node["name"]["amenity"~"^(bus_station|ferry_terminal)$"]',
        'node["name"]["aeroway"="aerodrome"]',
    ],
    "entertainment": [
        'node["name"]["tourism"~"^(attraction|museum|gallery|theme_park|viewpoint)$"]',
        'node["name"]["leisure"~"^(park|water_park|amusement_arcade)$"]',
        'node["name"]["amenity"~"^(theatre|cinema|arts_centre)$"]',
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
        raw_endpoint = (
            endpoint if endpoint is not None else os.getenv("OSM_OVERPASS_URL", "https://overpass-api.de/api/interpreter")
        )
        self.endpoint = str(raw_endpoint).strip()
        if not (self.endpoint.startswith("https://") or self.endpoint.startswith("http://")):
            raise PlacesProviderUnavailableError("OSM Overpass endpoint URL is invalid")
        self.timeout_seconds = validate_timeout_seconds(
            timeout_seconds,
            name="PLACES_TIMEOUT_SECONDS",
            error_cls=PlacesProviderUnavailableError,
        )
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
        except (http.client.HTTPException, OSError):
            raise PlacesProviderUnavailableError("OSM Overpass API connection failed") from None

        try:
            payload = json.loads(raw.decode("utf-8"))
            if not isinstance(payload, dict):
                raise TypeError("payload must be a JSON object")
            elements = payload["elements"]
            if not isinstance(elements, list):
                raise TypeError("elements must be a list")
        except (KeyError, TypeError, ValueError, UnicodeDecodeError):
            raise PlacesProviderResponseError("OSM Overpass API returned invalid JSON") from None

        matches: list[tuple[float, str, dict]] = []
        seen_ids: set[str] = set()
        for elem in elements:
            if not isinstance(elem, dict):
                continue
            tags = elem.get("tags") or {}
            if not isinstance(tags, dict):
                continue
            name = tags.get("name")
            p_lat = elem.get("lat")
            p_lon = elem.get("lon")
            elem_id = elem.get("id")
            if (
                not isinstance(name, str)
                or not name.strip()
                or elem_id is None
                or isinstance(p_lat, bool)
                or isinstance(p_lon, bool)
                or not isinstance(p_lat, (int, float))
                or not isinstance(p_lon, (int, float))
            ):
                continue
            lat_f = float(p_lat)
            lon_f = float(p_lon)
            if (
                not math.isfinite(lat_f)
                or not math.isfinite(lon_f)
                or not (-90.0 <= lat_f <= 90.0)
                or not (-180.0 <= lon_f <= 180.0)
            ):
                continue
            resolved_cat = category or _classify_osm_tags(tags)
            if resolved_cat is None:
                continue
            distance = haversine_meters(lat, lon, lat_f, lon_f)
            if distance > radius_m:
                continue
            provider_id = f"osm-{elem.get('type', 'node')}-{elem_id}"
            if provider_id in seen_ids:
                continue
            seen_ids.add(provider_id)
            address = _format_osm_address(tags)
            item = {
                "provider_id": provider_id,
                "name": name.strip(),
                "category": resolved_cat,
                "latitude": lat_f,
                "longitude": lon_f,
                "source": self.source,
                "is_fallback": self.is_fallback,
                "explanation": format_distance_explanation(distance, address),
            }
            if address:
                item["address"] = address
            matches.append((distance, provider_id, item))

        matches.sort(key=lambda entry: (entry[0], entry[1]))
        return [entry[2] for entry in matches[: self.limit]]
