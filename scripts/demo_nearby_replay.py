"""Reproducible Nearby Places demo & verification runner (seed replay, fallback, optional OSM live).

Runs directly against the real Flask Nearby route handler and adapters without requiring
PostgreSQL/Redis/Docker. Prints filtered provider/fallback/API logs without secrets.
"""
import argparse
import io
import json
import logging
from pathlib import Path
import sys
import types

from flask import Flask

ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = ROOT / "services"
AI_SERVICE_DIR = SERVICES_DIR / "ai-service"
for path in (str(SERVICES_DIR), str(AI_SERVICE_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

try:
    import shared.factory  # noqa: F401
except ModuleNotFoundError:
    stub_factory = types.ModuleType("shared.factory")
    stub_factory.create_service = lambda *args, **kwargs: None
    sys.modules["shared.factory"] = stub_factory

from shared.http import configure_http, problem  # noqa: E402
from shared.validation import InputError  # noqa: E402

from app.adapters.places_osm import OsmPlacesProvider  # noqa: E402
from app.api.routes import OPERATIONS  # noqa: E402
from app.ports import PlacesProviderRateLimitError, PlacesProviderTimeoutError  # noqa: E402

DANANG_HOTEL_ID = "10000000-0000-4000-8000-000000000002"
HANOI_HOTEL_ID = "10000000-0000-4000-8000-000000000001"
MISSING_HOTEL_ID = "10000000-0000-4000-8000-000000000999"


class DemoHotelClient:
    """In-memory demo catalog matching docs/data-design/002_demo_seed.sql coordinates."""

    HOTELS = {
        HANOI_HOTEL_ID: {
            "id": HANOI_HOTEL_ID,
            "name": "HotelGenie Hà Nội Demo",
            "city": "Hà Nội",
            "address": "Hoàn Kiếm, Hà Nội, Việt Nam",
            "latitude": 21.028800,
            "longitude": 105.852200,
        },
        DANANG_HOTEL_ID: {
            "id": DANANG_HOTEL_ID,
            "name": "HotelGenie Đà Nẵng Demo",
            "city": "Đà Nẵng",
            "address": "Hải Châu, Đà Nẵng, Việt Nam",
            "latitude": 16.061400,
            "longitude": 108.224000,
        },
    }

    def get_hotel(self, hotel_id: str) -> dict:
        if hotel_id not in self.HOTELS:
            raise InputError(404, "NOT_FOUND", "Hotel not found")
        return self.HOTELS[hotel_id]


class FailingLiveProvider:
    source = "osm"
    is_fallback = False

    def __init__(self, error: Exception):
        self._error = error

    def search_nearby(self, lat: float, lon: float, radius_m: int, category: str | None = None) -> list[dict]:
        raise self._error


def _build_app(places_provider=None, config=None) -> tuple[Flask, io.StringIO]:
    log_stream = io.StringIO()
    handler = logging.StreamHandler(log_stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))

    for logger_name in ("ai-service", "app.services.nearby_service"):
        lg = logging.getLogger(logger_name)
        lg.handlers = [handler]
        lg.setLevel(logging.INFO)
        lg.propagate = False

    app = Flask("ai-service", static_folder=None)
    app.config["TESTING"] = True
    if config:
        app.config.update(config)
    configure_http(app, "ai-service")

    @app.errorhandler(InputError)
    def invalid_input(error):
        return problem(error.status, error.code, error.detail)

    for name, method, rule, _policy, *handlers in OPERATIONS:
        fn = handlers[0] if handlers else None
        if fn is not None:
            app.add_url_rule(rule, name, fn, methods=[method])

    app.extensions["hotel_client"] = DemoHotelClient()
    if places_provider is not None:
        app.extensions["places_provider"] = places_provider
    return app, log_stream


def _call(client, label: str, path: str, log_stream: io.StringIO):
    log_stream.truncate(0)
    log_stream.seek(0)
    resp = client.get(path)
    body = resp.get_json()
    summary = {
        "scenario": label,
        "request": f"GET {path}",
        "status": resp.status_code,
        "content_type": resp.mimetype,
        "request_id": resp.headers.get("X-Request-ID"),
    }
    if resp.status_code == 200:
        summary["source"] = body["source"]
        summary["is_fallback"] = body["is_fallback"]
        summary["count"] = len(body["data"])
        summary["sample_ids"] = [item["provider_id"] for item in body["data"][:5]]
        if body["data"]:
            summary["first_item"] = {
                "provider_id": body["data"][0]["provider_id"],
                "name": body["data"][0]["name"],
                "category": body["data"][0]["category"],
                "source": body["data"][0]["source"],
                "is_fallback": body["data"][0]["is_fallback"],
                "explanation": body["data"][0].get("explanation"),
            }
    else:
        summary["error_code"] = body.get("code")
        summary["detail"] = body.get("detail")

    logs = [line for line in log_stream.getvalue().splitlines() if line.strip()]
    summary["logs"] = logs
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return resp.status_code, body


def run_seed_replay():
    app, logs = _build_app(config={"PLACES_PROVIDER": "seed"})
    client = app.test_client()
    _call(client, "seed_200_danang_food_1500m", f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1500", logs)
    _call(client, "seed_200_hanoi_all_1000m", f"/api/v1/hotels/{HANOI_HOTEL_ID}/nearby-places?radius_m=1000", logs)
    _call(client, "seed_200_danang_transport_2000m", f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=transport&radius_m=2000", logs)
    _call(client, "api_400_invalid_category", f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=shopping", logs)
    _call(client, "api_400_radius_out_of_range", f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?radius_m=50", logs)
    _call(client, "api_404_missing_hotel", f"/api/v1/hotels/{MISSING_HOTEL_ID}/nearby-places", logs)


def run_fallback_demo():
    for label, err in (
        ("fallback_timeout_to_seed", PlacesProviderTimeoutError("Simulated Overpass timeout")),
        ("fallback_quota_429_to_seed", PlacesProviderRateLimitError("Simulated Overpass 429")),
    ):
        app, logs = _build_app(places_provider=FailingLiveProvider(err))
        client = app.test_client()
        _call(client, label, f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1000", logs)


def run_osm_live(timeout_seconds: float):
    app, logs = _build_app(places_provider=OsmPlacesProvider(timeout_seconds=timeout_seconds))
    client = app.test_client()
    _call(client, "osm_live_danang_food_1000m", f"/api/v1/hotels/{DANANG_HOTEL_ID}/nearby-places?category=food&radius_m=1000", logs)
    _call(client, "osm_live_hanoi_entertainment_1000m", f"/api/v1/hotels/{HANOI_HOTEL_ID}/nearby-places?category=entertainment&radius_m=1000", logs)


def main():
    parser = argparse.ArgumentParser(description="Nearby Places demo & replay runner")
    parser.add_argument("--mode", choices=("seed", "fallback", "osm", "all"), default="all")
    parser.add_argument("--osm-timeout", type=float, default=8.0)
    args = parser.parse_args()

    if args.mode in ("seed", "all"):
        run_seed_replay()
    if args.mode in ("fallback", "all"):
        run_fallback_demo()
    if args.mode in ("osm", "all"):
        run_osm_live(args.osm_timeout)


if __name__ == "__main__":
    main()
