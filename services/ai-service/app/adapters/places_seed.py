import json
import math
import os
from pathlib import Path

from ..geo import format_distance_explanation, haversine_meters
from ..ports import PlacesProviderUnavailableError


def _resolve_seed_path(seed_path: str | Path | None = None) -> Path:
    explicit = str(seed_path).strip() if seed_path is not None else ""
    if not explicit:
        explicit = (os.getenv("PLACES_SEED_PATH") or "").strip()
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return candidate
        raise PlacesProviderUnavailableError(f"Places seed file not found: {candidate}")

    # Container image bundles docs/data-design/places_seed.json into app/data/places_seed.json;
    # local checkout falls back directly to the canonical repository file.
    candidates = [
        Path(__file__).resolve().parents[1] / "data" / "places_seed.json",
        Path(__file__).resolve().parents[4] / "docs" / "data-design" / "places_seed.json",
    ]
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
        if not isinstance(payload, dict):
            raise PlacesProviderUnavailableError("Invalid places seed format")
        places = payload.get("places")
        if not isinstance(places, list):
            raise PlacesProviderUnavailableError("Invalid places seed format")
        self._places_cache = places
        return places

    def search_nearby(
        self, lat: float, lon: float, radius_m: int, category: str | None = None
    ) -> list[dict]:
        matches: list[tuple[float, str, dict]] = []
        seen_ids: set[str] = set()
        for place in self._load_places():
            if not isinstance(place, dict):
                continue
            place_category = place.get("category")
            if category is not None and place_category != category:
                continue
            provider_id = place.get("provider_id")
            name = place.get("name")
            if not isinstance(provider_id, str) or not provider_id.strip():
                continue
            if not isinstance(name, str) or not name.strip():
                continue
            provider_id = provider_id.strip()
            if provider_id in seen_ids:
                continue

            p_lat = place.get("latitude")
            p_lon = place.get("longitude")
            if (
                isinstance(p_lat, bool)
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

            distance = haversine_meters(lat, lon, lat_f, lon_f)
            if distance <= radius_m:
                seen_ids.add(provider_id)
                address = place.get("address")
                clean_address = address.strip() if isinstance(address, str) and address.strip() else None
                item = {
                    "provider_id": provider_id,
                    "name": name.strip(),
                    "category": str(place_category),
                    "latitude": lat_f,
                    "longitude": lon_f,
                    "source": self.source,
                    "is_fallback": self.is_fallback,
                    "explanation": format_distance_explanation(distance, clean_address),
                }
                if clean_address:
                    item["address"] = clean_address
                matches.append((distance, provider_id, item))

        matches.sort(key=lambda entry: (entry[0], entry[1]))
        return [entry[2] for entry in matches[: self.limit]]


__all__ = [
    "SeedPlacesProvider",
    "format_distance_explanation",
    "haversine_meters",
]
