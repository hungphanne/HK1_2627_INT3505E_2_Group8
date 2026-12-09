import math

CATEGORY_LABELS_VI = {
    "food": "ăn uống",
    "transport": "giao thông",
    "entertainment": "giải trí",
}


def validate_timeout_seconds(
    raw_value,
    *,
    name: str,
    error_cls: type[Exception] = ValueError,
) -> float:
    """Validate that a timeout is a finite, strictly positive real number.

    Explicitly rejects booleans, None, empty/non-numeric strings, NaN, +/-Infinity,
    and zero or negative numbers.
    """
    if isinstance(raw_value, bool) or raw_value is None:
        raise error_cls(f"{name} must be a finite positive number")
    if isinstance(raw_value, str):
        cleaned = raw_value.strip()
        if not cleaned:
            raise error_cls(f"{name} must be a finite positive number")
        raw_value = cleaned
    try:
        timeout = float(raw_value)
    except (TypeError, ValueError):
        raise error_cls(f"{name} must be a finite positive number") from None
    if not math.isfinite(timeout) or timeout <= 0.0:
        raise error_cls(f"{name} must be a finite positive number")
    return timeout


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
    a = min(1.0, max(0.0, a))
    return 2.0 * earth_radius_m * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def format_distance_text(distance_m: float) -> str:
    """Format a measured distance in meters to a deterministic Vietnamese string."""
    safe_distance = max(0.0, float(distance_m))
    if safe_distance < 1000:
        return f"{max(10, int(round(safe_distance / 10.0) * 10))} m"
    return f"{safe_distance / 1000.0:.1f} km".replace(".", ",")


def format_distance_explanation(
    distance_m: float,
    address: str | None = None,
    category: str | None = None,
) -> str:
    """Format a deterministic Vietnamese explanation grounded solely in verified facts."""
    dist_text = format_distance_text(distance_m)
    cat_label = CATEGORY_LABELS_VI.get(category or "")
    prefix = f"Địa điểm {cat_label} cách" if cat_label else "Cách"
    if isinstance(address, str) and address.strip():
        return f"{prefix} khách sạn khoảng {dist_text} ({address.strip()})."
    return f"{prefix} khách sạn khoảng {dist_text}."
