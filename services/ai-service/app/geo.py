import math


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


def format_distance_explanation(distance_m: float, address: str | None = None) -> str:
    """Format a deterministic Vietnamese explanation grounded in calculated distance."""
    safe_distance = max(0.0, float(distance_m))
    if safe_distance < 1000:
        dist_text = f"{max(10, int(round(safe_distance / 10.0) * 10))} m"
    else:
        dist_text = f"{safe_distance / 1000.0:.1f} km".replace(".", ",")
    if isinstance(address, str) and address.strip():
        return f"Cách khách sạn khoảng {dist_text} ({address.strip()})."
    return f"Cách khách sạn khoảng {dist_text}."
