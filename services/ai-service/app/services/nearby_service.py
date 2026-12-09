import json
import logging
import math
import re

from shared.validation import InputError

from ..geo import (
    format_distance_explanation,
    format_distance_text,
    haversine_meters,
)
from ..ports import (
    HotelCatalogClient,
    PlacesExplainer,
    PlacesProvider,
    PlacesProviderError,
    PlacesProviderResponseError,
)

logger = logging.getLogger(__name__)

VALID_CATEGORIES = ("food", "transport", "entertainment")
VALID_SOURCES = ("google", "osm", "seed")
MAX_EXPLANATION_LENGTH = 220

_DISTANCE_TOKEN_RE = re.compile(r"\b\d+(?:,\d+)?\s*(?:m|km)\b")
_DISALLOWED_MARKUP_OR_LINK_RE = re.compile(
    r"(?:https?://|www\.|\S+@\S+|```|<[^>]+>|\*\*)",
    re.IGNORECASE,
)
_UNVERIFIED_CLAIM_RE = re.compile(
    r"(?<!\w)(?:"
    # Ratings, reviews, popularity, subjective quality claims
    r"sao|stars?|đánh\s+giá|reviews?|chấm\s+điểm|điểm\s+đánh\s+giá|điểm\s+số|xếp\s+hạng|"
    r"nổi\s+tiếng|ngon|tuyệt\s+vời|hấp\s+dẫn|"
    r"yêu\s+thích|uy\s+tín|chất\s+lượng|hàng\s+đầu|tốt\s+nhất|famous|popular|best|top|rated|"
    # Prices, currency, promotions
    r"giá|vnđ|vnd|đồng|triệu|nghìn|ngàn|miễn\s+phí|free|rẻ|đắt|khuyến\s+mãi|giảm\s+giá|ưu\s+đãi|"
    r"price|cheap|cost|"
    # Opening hours, schedules
    r"mở\s+cửa|đóng\s+cửa|giờ|hàng\s+ngày|cả\s+ngày|cuối\s+tuần|open|close|hours|daily|"
    # Unverified menus, specialties, amenities, atmosphere, staff
    r"món\s+ăn|đặc\s+sản|thực\s+đơn|menu|ăn\s+vặt|hải\s+sản|wifi|wi-fi|đỗ\s+xe|gửi\s+xe|parking|"
    r"nhân\s+viên|phục\s+vụ|không\s+gian|view|lịch\s+sử|cổ\s+kính|truyền\s+thống|hiện\s+đại|"
    r"sang\s+trọng|sạch\s+sẽ|đông\s+khách|yên\s+tĩnh"
    r")(?!\w)",
    re.IGNORECASE,
)
_UNVERIFIED_ADDRESS_REF_RE = re.compile(
    r"(?<!\w)(?:địa\s+chỉ|đường|phố|quận|phường|số\s+nhà)(?!\w)",
    re.IGNORECASE,
)


def _scrub_verified_source_tokens(
    text_lower: str,
    candidate: dict,
    expected_distance_text: str | None,
) -> str:
    """Remove verified source strings (name, address parts, measured distance) before inspection."""
    tokens: list[str] = []
    name = candidate.get("name")
    if isinstance(name, str) and name.strip():
        tokens.append(name.strip().lower())
    address = candidate.get("address")
    if isinstance(address, str) and address.strip():
        clean_addr = address.strip().lower()
        tokens.append(clean_addr)
        for part in clean_addr.split(","):
            part_clean = part.strip()
            if len(part_clean) >= 3:
                tokens.append(part_clean)
    if expected_distance_text:
        tokens.append(expected_distance_text.strip().lower())

    scrubbed = text_lower
    for token in sorted(set(tokens), key=len, reverse=True):
        scrubbed = scrubbed.replace(token, " ")
    return scrubbed


def verify_grounded_explanation(
    raw_text: str | None,
    candidate: dict,
    expected_distance_text: str | None = None,
) -> tuple[str | None, str | None]:
    """Verify an explanation introduces zero unverified claims beyond verified source facts.

    Returns (clean_explanation, None) if valid, or (None, rejection_reason) if rejected.
    """
    if not isinstance(raw_text, str):
        return None, "non_string"
    cleaned = " ".join(raw_text.split())
    if not cleaned:
        return None, "empty"
    if len(cleaned) > MAX_EXPLANATION_LENGTH:
        return None, "too_long"
    if _DISALLOWED_MARKUP_OR_LINK_RE.search(cleaned):
        return None, "markup_or_link"

    lowered = cleaned.lower()
    if expected_distance_text and expected_distance_text.lower() not in lowered:
        return None, "missing_verified_distance"

    scrubbed = _scrub_verified_source_tokens(lowered, candidate, expected_distance_text)

    if any(ch.isdigit() for ch in scrubbed):
        return None, "unverified_number"
    if _UNVERIFIED_CLAIM_RE.search(scrubbed):
        return None, "unverified_claim"
    if not candidate.get("address") and _UNVERIFIED_ADDRESS_REF_RE.search(scrubbed):
        return None, "unverified_address"

    return cleaned, None


def _validate_coordinates(hotel: dict) -> tuple[float, float]:
    lat = hotel.get("latitude")
    lon = hotel.get("longitude")
    if (
        isinstance(lat, bool)
        or isinstance(lon, bool)
        or not isinstance(lat, (int, float))
        or not isinstance(lon, (int, float))
    ):
        raise InputError(400, "INVALID_REQUEST", "Hotel coordinates are missing or invalid")
    lat_f = float(lat)
    lon_f = float(lon)
    if (
        not math.isfinite(lat_f)
        or not math.isfinite(lon_f)
        or not (-90.0 <= lat_f <= 90.0)
        or not (-180.0 <= lon_f <= 180.0)
    ):
        raise InputError(400, "INVALID_REQUEST", "Hotel coordinates are out of range")
    return lat_f, lon_f


def _normalize_place(
    raw: dict,
    expected_source: str,
    is_fallback: bool,
    hotel_lat: float,
    hotel_lon: float,
    radius_m: int,
    requested_category: str | None = None,
) -> tuple[float, dict] | None:
    if not isinstance(raw, dict):
        raise PlacesProviderResponseError("Place entry must be a dict")
    raw_id = raw.get("provider_id")
    raw_name = raw.get("name")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise PlacesProviderResponseError("Place entry is missing a valid provider_id")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise PlacesProviderResponseError("Place entry is missing a valid name")

    category = raw.get("category")
    if category not in VALID_CATEGORIES:
        raise PlacesProviderResponseError(f"Invalid place category: {category!r}")
    if requested_category is not None and category != requested_category:
        return None

    lat = raw.get("latitude")
    lon = raw.get("longitude")
    if (
        isinstance(lat, bool)
        or isinstance(lon, bool)
        or not isinstance(lat, (int, float))
        or not isinstance(lon, (int, float))
    ):
        raise PlacesProviderResponseError("Invalid place coordinates")
    lat_f = float(lat)
    lon_f = float(lon)
    if (
        not math.isfinite(lat_f)
        or not math.isfinite(lon_f)
        or not (-90.0 <= lat_f <= 90.0)
        or not (-180.0 <= lon_f <= 180.0)
    ):
        raise PlacesProviderResponseError("Place coordinates are out of range")

    distance_m = haversine_meters(hotel_lat, hotel_lon, lat_f, lon_f)
    if distance_m > radius_m:
        return None

    address = raw.get("address")
    clean_address = address.strip() if isinstance(address, str) and address.strip() else None

    place = {
        "provider_id": raw_id.strip(),
        "name": raw_name.strip(),
        "category": category,
        "latitude": lat_f,
        "longitude": lon_f,
        "source": expected_source,
        "is_fallback": is_fallback,
    }
    if clean_address:
        place["address"] = clean_address

    dist_text = format_distance_text(distance_m)
    verified_provider_expl, _ = verify_grounded_explanation(
        raw.get("explanation"), place, expected_distance_text=dist_text
    )
    place["explanation"] = verified_provider_expl or format_distance_explanation(
        distance_m, clean_address, category=category
    )
    return distance_m, place


def _normalize_and_rank_candidates(
    raw_places: list[dict],
    expected_source: str,
    is_fallback: bool,
    hotel_lat: float,
    hotel_lon: float,
    radius_m: int,
    requested_category: str | None = None,
    limit: int = 20,
) -> tuple[list[dict], dict[str, float]]:
    if not isinstance(raw_places, list):
        raise PlacesProviderResponseError("Places provider output must be a list")

    deduped: dict[str, tuple[float, dict]] = {}
    for item in raw_places:
        normalized = _normalize_place(
            item,
            expected_source=expected_source,
            is_fallback=is_fallback,
            hotel_lat=hotel_lat,
            hotel_lon=hotel_lon,
            radius_m=radius_m,
            requested_category=requested_category,
        )
        if normalized is None:
            continue
        distance_m, place = normalized
        pid = place["provider_id"]
        if pid not in deduped or distance_m < deduped[pid][0]:
            deduped[pid] = (distance_m, place)

    ordered = sorted(deduped.values(), key=lambda entry: (entry[0], entry[1]["provider_id"]))[:limit]
    candidates = [entry[1] for entry in ordered]
    distances_by_id = {entry[1]["provider_id"]: entry[0] for entry in ordered}
    return candidates, distances_by_id


def _expected_distance_text_for(
    candidate: dict, distances_by_id: dict[str, float] | None
) -> str | None:
    pid = candidate["provider_id"]
    if distances_by_id is not None and pid in distances_by_id:
        return format_distance_text(distances_by_id[pid])
    raw = str(candidate.get("explanation") or "")
    match = _DISTANCE_TOKEN_RE.search(raw)
    return match.group(0) if match else None


def rank_and_explain_places(
    candidates: list[dict],
    explainer: PlacesExplainer | None = None,
    preference: str | None = None,
    distances_by_id: dict[str, float] | None = None,
) -> list[dict]:
    """Apply AI ranking/explanation strictly bounded to verified provider facts (FR-PLACE-04).

    Guarantees:
    - Output provider_ids are strictly a subset of provider candidates (hallucinated IDs dropped).
    - Provider-owned fields (provider_id, name, category, latitude, longitude, address, source,
      is_fallback) are immutable and can never be modified by an explainer.
    - Explanations are verified to contain zero unverified claims (no fabricated hours, prices,
      ratings, menus, URLs, extra numbers, wrong distances, or invented addresses); rejected
      explanations revert to the deterministic provider-grounded distance explanation.
    - If explainer errors or returns malformed/ungrounded output, deterministic provider ordering
      and distance-grounded explanations are preserved.
    """
    if not candidates or explainer is None:
        return [dict(item) for item in candidates]

    whitelist = {item["provider_id"]: dict(item) for item in candidates}
    candidates_snapshot = [dict(item) for item in candidates]

    try:
        suggestion = explainer.explain_places(candidates_snapshot, preference)
    except Exception as exc:
        logger.warning(
            json.dumps(
                {
                    "event": "places_explainer_failed",
                    "error_type": type(exc).__name__,
                }
            )
        )
        return [dict(item) for item in candidates]

    if not isinstance(suggestion, dict) or not isinstance(suggestion.get("items"), list):
        logger.warning(json.dumps({"event": "places_explainer_invalid_format"}))
        return [dict(item) for item in candidates]

    ranked: list[dict] = []
    seen: set[str] = set()
    dropped_unknown = 0
    rejected_explanations = 0

    for entry in suggestion["items"]:
        if not isinstance(entry, dict):
            continue
        pid = entry.get("provider_id")
        if not isinstance(pid, str) or pid not in whitelist:
            dropped_unknown += 1
            continue
        if pid in seen:
            continue
        seen.add(pid)

        # Always start from immutable provider record; never trust coordinates/name/address from LLM.
        grounded = dict(whitelist[pid])
        llm_explanation = entry.get("explanation")
        if llm_explanation is not None:
            expected_dist = _expected_distance_text_for(grounded, distances_by_id)
            verified, reason = verify_grounded_explanation(
                llm_explanation, grounded, expected_distance_text=expected_dist
            )
            if verified is not None:
                grounded["explanation"] = verified
            else:
                rejected_explanations += 1
                logger.warning(
                    json.dumps(
                        {
                            "event": "places_explainer_rejected_unverified_explanation",
                            "provider_id": pid,
                            "reason": reason,
                        }
                    )
                )
        ranked.append(grounded)

    if dropped_unknown:
        logger.warning(
            json.dumps(
                {
                    "event": "places_explainer_dropped_unknown_ids",
                    "dropped_count": dropped_unknown,
                }
            )
        )

    if not ranked:
        logger.warning(json.dumps({"event": "places_explainer_no_valid_candidates"}))
        return [dict(item) for item in candidates]

    # Append remaining provider-backed candidates in deterministic distance order.
    for candidate in candidates:
        if candidate["provider_id"] not in seen:
            ranked.append(dict(candidate))

    if rejected_explanations:
        logger.info(
            json.dumps(
                {
                    "event": "places_explainer_grounding_enforced",
                    "rejected_explanations": rejected_explanations,
                }
            )
        )
    return ranked


def get_nearby_places_for_hotel(
    hotel_id: str,
    hotel_client: HotelCatalogClient,
    places_provider: PlacesProvider,
    fallback_provider: PlacesProvider | None = None,
    category: str | None = None,
    radius_m: int = 1000,
    explainer: PlacesExplainer | None = None,
    limit: int = 20,
) -> dict:
    """Fetch hotel coordinates from Hotel Service and return nearby places."""
    if category is not None and category not in VALID_CATEGORIES:
        raise InputError(
            400,
            "INVALID_REQUEST",
            "category must be one of: food, transport, entertainment",
        )
    if not isinstance(radius_m, int) or isinstance(radius_m, bool) or not (100 <= radius_m <= 5000):
        raise InputError(400, "INVALID_REQUEST", "radius_m must be between 100 and 5000")

    hotel = hotel_client.get_hotel(hotel_id)
    lat, lon = _validate_coordinates(hotel)

    provider_source = getattr(places_provider, "source", "seed")
    if provider_source not in VALID_SOURCES:
        provider_source = "seed"
    is_fallback = bool(getattr(places_provider, "is_fallback", provider_source == "seed"))

    final_source = provider_source
    final_is_fallback = is_fallback

    try:
        raw_places = places_provider.search_nearby(lat, lon, radius_m, category)
        candidates, distances_by_id = _normalize_and_rank_candidates(
            raw_places=raw_places,
            expected_source=provider_source,
            is_fallback=is_fallback,
            hotel_lat=lat,
            hotel_lon=lon,
            radius_m=radius_m,
            requested_category=category,
            limit=limit,
        )
    except PlacesProviderError as exc:
        if fallback_provider is None or places_provider is fallback_provider:
            raise
        logger.warning(
            json.dumps(
                {
                    "event": "places_provider_fallback",
                    "hotel_id": hotel_id,
                    "primary_source": provider_source,
                    "fallback_source": "seed",
                    "error_type": type(exc).__name__,
                }
            )
        )
        raw_places = fallback_provider.search_nearby(lat, lon, radius_m, category)
        final_source = "seed"
        final_is_fallback = True
        candidates, distances_by_id = _normalize_and_rank_candidates(
            raw_places=raw_places,
            expected_source=final_source,
            is_fallback=final_is_fallback,
            hotel_lat=lat,
            hotel_lon=lon,
            radius_m=radius_m,
            requested_category=category,
            limit=limit,
        )

    ranked = rank_and_explain_places(
        candidates=candidates,
        explainer=explainer,
        preference=category,
        distances_by_id=distances_by_id,
    )
    logger.info(
        json.dumps(
            {
                "event": "nearby_places_resolved",
                "hotel_id": hotel_id,
                "source": final_source,
                "is_fallback": final_is_fallback,
                "category": category,
                "radius_m": radius_m,
                "count": len(ranked),
                "explainer": type(explainer).__name__ if explainer is not None else None,
            }
        )
    )
    return {
        "data": ranked,
        "source": final_source,
        "is_fallback": final_is_fallback,
    }
