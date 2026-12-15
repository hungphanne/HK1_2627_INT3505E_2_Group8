"""Rank verified catalog rooms against the complete, versioned OSM snapshot."""
from datetime import datetime
import logging
from time import monotonic
from zoneinfo import ZoneInfo

from flask import current_app, has_app_context
from shared.validation import InputError
from ..adapters.places_snapshot import snapshot
from ..geo import haversine_meters
from ..ports import AIProviderResponseError, DependencyUnavailableError
from .search_service import (
    FILTER_KEYS, CLARIFICATION_ORDER, validate_and_normalize_filters,
    validate_hotel_item, validate_room_item,
)

LABELS = {"cafe": "quán cà phê", "restaurant": "nhà hàng", "bar": "quán bar",
          "pub": "pub", "nightclub": "hộp đêm", "park": "công viên",
          "attraction": "điểm tham quan", "transport": "đầu mối giao thông",
          "nightlife": "địa điểm vui chơi về đêm"}
NIGHT = {"bar", "pub", "nightclub"}
TRANSPORT = {"bus_station", "station", "ferry_terminal"}


def exact(obj, keys):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise AIProviderResponseError("Unexpected intent fields")


def normalize(raw, prompt):
    exact(raw, ("filters", "radius_m", "preferences", "unresolved"))
    exact(raw["filters"], FILTER_KEYS)
    filters = validate_and_normalize_filters(raw["filters"])
    radius = raw["radius_m"]
    if radius is not None and (type(radius) is not int or not 100 <= radius <= 5000):
        raise AIProviderResponseError("Invalid radius")
    levels = {}
    if not isinstance(raw["preferences"], list) or not isinstance(raw["unresolved"], list):
        raise AIProviderResponseError("Invalid intent arrays")
    for item in raw["preferences"]:
        exact(item, ("target", "priority"))
        target, level = item["target"], item["priority"]
        if not isinstance(target, str) or target not in LABELS or level not in ("high", "normal"):
            raise AIProviderResponseError("Invalid preference")
        if levels.get(target) != "high":
            levels[target] = level
    if NIGHT.issubset(levels):
        levels.pop("nightlife", None)
    for item in raw["unresolved"]:
        exact(item, ("text", "reason"))
        if (not isinstance(item["text"], str) or not item["text"].strip() or
                item["text"] not in prompt or item["reason"] not in ("unsupported", "ambiguous")):
            raise AIProviderResponseError("Invalid unresolved preference")
    return dict(filters=filters, radius_m=radius or 1000, unresolved=raw["unresolved"],
                preferences=[dict(target=t, priority=levels[t]) for t in sorted(levels)])


def score(hotel, preferences, groups, radius):
    evidence, sentences = [], []
    weighted = weights = 0
    specific = {p["target"] for p in preferences} & NIGHT
    for pref in preferences:
        target = pref["target"]
        kinds = {target}
        if target == "nightlife":
            kinds = NIGHT - specific
        elif target == "transport":
            kinds = TRANSPORT
        count = 0
        nearest = None
        for kind in sorted(kinds):
            for p in groups.get(kind, ()):
                d = haversine_meters(hotel["latitude"], hotel["longitude"], p["latitude"], p["longitude"])
                if d <= radius:
                    count += 1
                    if nearest is None or (d, p["provider_id"]) < nearest[:2]:
                        nearest = (d, p["provider_id"], p)
        point = None
        weight = 2 if pref["priority"] == "high" else 1
        weights += weight
        description = f'Snapshot ghi nhận {count} {LABELS[target]} trong {radius} m.'
        if target == "nightlife" and specific:
            description += " Đã tách các loại được yêu cầu riêng."
        if nearest:
            d, ident, poi = nearest
            name = poi["name"]
            point = dict(provider_id=ident, name=name, distance_m=round(d),
                         latitude=poi["latitude"], longitude=poi["longitude"])
            weighted += weight * (0.4 * min(count / 5, 1) + 0.6 * (1 - d / radius))
            description += f' Gần nhất là {name}, cách khoảng {round(d)} m theo đường chim bay.'
        sentences.append(description)
        evidence.append(dict(target=target, count=count, nearest=point))
    return (100 * weighted / weights if weights else None, evidence,
            " ".join(sentences) or "Xếp theo giá phòng khả dụng thấp nhất mỗi đêm.")


def recommend(prompt, gemini_adapter, hotel_client, deadline=None):
    start = monotonic()
    today = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat()
    intent = normalize(gemini_adapter.parse_recommendation(prompt, today), prompt)
    intent_ms = (monotonic() - start) * 1000
    filters = intent["filters"]
    missing = [key for key in CLARIFICATION_ORDER if filters[key] is None]
    rows = []
    result = dict(**intent, needs_clarification=bool(missing), clarification_fields=missing,
                  availability_verified=not missing, snapshot=None, recommendations=rows)
    if missing:
        return result
    for hotel in hotel_client.list_hotels(filters):
        validate_hotel_item(hotel)
        if hotel["city"].strip().casefold() != filters["city"].casefold():
            raise DependencyUnavailableError("Hotel violates city filter")
        rooms = []
        for item in hotel_client.list_hotel_rooms(hotel["id"], filters):
            room = validate_room_item(item)
            price = room["price_per_night_vnd"]
            if (room["hotel_id"].lower() != hotel["id"].lower() or not room["active"] or
                    room["capacity"] < filters["guests"] or price < (filters["min_price_vnd"] or 0) or
                    (filters["max_price_vnd"] is not None and price > filters["max_price_vnd"])):
                raise DependencyUnavailableError("Room violates booking constraints")
            rooms.append(room)
        if rooms:
            rooms.sort(key=lambda r: (r["price_per_night_vnd"], r["id"].lower()))
            rows.append(dict(hotel={k: hotel[k] for k in ("id", "name", "latitude", "longitude")}, rooms=rooms))
    local = monotonic()
    groups = {}
    if rows and intent["preferences"]:
        ids, groups, result["snapshot"] = snapshot()
        if any(row["hotel"]["id"].lower() not in ids for row in rows):
            raise InputError(422, "VALIDATION_ERROR", "Catalog outside snapshot coverage")
    for row in rows:
        row["score"], row["evidence"], row["explanation"] = score(
            row["hotel"], intent["preferences"], groups, intent["radius_m"])
    rows.sort(key=lambda r: (-(r["score"] or 0), r["rooms"][0]["price_per_night_vnd"], r["hotel"]["id"].lower()))
    for row in rows:
        if row["score"] is not None:
            row["score"] = round(row["score"], 2)
    if deadline is not None and monotonic() >= deadline:
        raise DependencyUnavailableError("Recommendation deadline exhausted")
    logger = current_app.logger if has_app_context() else logging.getLogger(__name__)
    logger.info("recommendation intent_ms=%.2f local_ms=%.2f", intent_ms, (monotonic() - local) * 1000)
    return result
