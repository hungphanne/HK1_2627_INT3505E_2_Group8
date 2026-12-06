import json
import math
import os
from pathlib import Path

from ..ports import PlacesProviderUnavailableError


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in meters between two WGS84 coordinates."""
    earth_radius_m = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2.0 * earth_radius_m * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def format_distance_explanation(distance_m: float, address: str | None = None) -> str:
    """Format a deterministic Vietnamese explanation grounded in calculated distance."""
    if distance_m < 1000:
        dist_text = f"{max(10, int(round(distance_m / 10.0) * 10))} m"
    else:
        dist_text = f"{distance_m / 1000.0:.1f} km".replace(".", ",")
    if address:
        return f"Cách khách sạn khoảng {dist_text} ({address})."
    return f"Cách khách sạn khoảng {dist_text}."


def _resolve_seed_path(seed_path: str | Path | None = None) -> Path:
    env_path = (seed_path or os.getenv("PLACES_SEED_PATH") or "").strip()
    candidates = []
    if env_path:
        candidates.append(Path(env_path))
    candidates.append(Path(__file__).resolve().parents[1] / "data" / "places_seed.json")
    candidates.append(Path(__file__).resolve().parents[4] / "docs" / "data-design" / "places_seed.json")

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise PlacesProviderUnavailableError("Places seed file not found")


class SeedPlacesProvider:
    """Deterministic seed-backed PlacesProvider with Haversine radius filtering."""

    source = "seed"
    is_fallback = True

    def __init__(self, seed_path: str | Path | None = None, limit: int = 20):
        self.seed_path = seed_path
        self.limit = limit
        self._places_cache: list[dict] | None = None

    def _load_places(self) -> list[dict]:
        if self._places_cache is not None:
            return self._places_cache
        path = _resolve_seed_path(self.seed_path)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise PlacesProviderUnavailableError(f"Failed to load places seed: {exc}") from None
        places = payload.get("places")
        if not isinstance(places, list):
            raise PlacesProviderUnavailableError("Invalid places seed format")
        self._places_cache = places
        return places

    def search_nearby(
        self, lat: float, lon: float, radius_m: int, category: str | None = None
    ) -> list[dict]:
        matches: list[tuple[float, str, dict]] = []
        for place in self._load_places():
            place_category = place.get("category")
            if category is not None and place_category != category:
                continue
            p_lat = place.get("latitude")
            p_lon = place.get("longitude")
            if not isinstance(p_lat, (int, float)) or not isinstance(p_lon, (int, float)):
                continue
            distance = haversine_meters(lat, lon, float(p_lat), float(p_lon))
            if distance <= radius_m:
                item = {
                    "provider_id": str(place["provider_id"]),
                    "name": str(place["name"]),
                    "category": str(place_category),
                    "latitude": float(p_lat),
                    "longitude": float(p_lon),
                    "source": self.source,
                    "is_fallback": self.is_fallback,
                    "explanation": format_distance_explanation(distance, place.get("address")),
                }
                if place.get("address"):
                    item["address"] = str(place["address"])
                matches.append((distance, item["provider_id"], item))

        matches.sort(key=lambda entry: (entry[0], entry[1]))
        return [entry[2] for entry in matches[: self.limit]]
