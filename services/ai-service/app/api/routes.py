"""Phase 1 routes copied from the public and internal contracts."""

OPERATIONS = (
    ("searchHotelsNaturalLanguage", "POST", "/api/v1/ai/searches", None),
    ("getNearbyPlaces", "GET", "/api/v1/hotels/<hotel_id>/nearby-places", None),
)
