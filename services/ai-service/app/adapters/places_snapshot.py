import os
from functools import lru_cache

from .places_seed import SeedPlacesProvider
from ..ports import PlacesProviderUnavailableError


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
