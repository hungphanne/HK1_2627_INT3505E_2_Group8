import json
import os
from pathlib import Path
from functools import lru_cache

from .places_seed import SeedPlacesProvider
from ..ports import DependencyUnavailableError, PlacesProviderUnavailableError


class OsmSnapshotPlacesProvider(SeedPlacesProvider):
    """Use the local snapshot with the same radius filtering as the seed."""

    source = "osm"
    is_fallback = False

    def _load_places(self):
        if not self.seed_path:
            raise PlacesProviderUnavailableError("PLACES_SNAPSHOT_PATH is required")
        return super()._load_places()


@lru_cache(maxsize=4)
def _provider(path):
    return OsmSnapshotPlacesProvider(path)


def snapshot_provider():
    return _provider(os.getenv("PLACES_SNAPSHOT_PATH", "").strip())


@lru_cache(maxsize=2)
def read_snapshot(path, version):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data["places"], list) or not isinstance(data["hotels"], list):
        raise ValueError("Invalid snapshot collections")
    seen = {}
    groups = {}
    for p in data["places"]:
        for key in ("provider_id", "name", "kind"):
            if not isinstance(p[key], str) or not p[key].strip():
                raise ValueError("Invalid snapshot POI")
        for key, bound in (("latitude", 90), ("longitude", 180)):
            if type(p[key]) not in (int, float) or not -bound <= p[key] <= bound:
                raise ValueError("Invalid snapshot coordinates")
        ident = p["provider_id"]
        if ident in seen:
            if p != seen[ident]:
                raise ValueError("Conflicting POI")
            continue
        seen[ident] = p
        groups.setdefault(p["kind"], []).append(p)
    meta = data["metadata"]
    for key in ("snapshot_utc", "attribution"):
        if not isinstance(meta[key], str) or not meta[key].strip():
            raise ValueError("Missing provenance")
    return ({h["id"].lower() for h in data["hotels"]}, groups,
            dict(origin="osm_snapshot", snapshot_utc=meta["snapshot_utc"], attribution=meta["attribution"]))


def snapshot():
    try:
        path = Path(os.environ.get("PLACES_SNAPSHOT_PATH", ""))
        return read_snapshot(path, path.stat().st_mtime_ns)
    except (AttributeError, KeyError, TypeError, OSError, ValueError) as exc:
        raise DependencyUnavailableError("Invalid OSM snapshot") from exc
