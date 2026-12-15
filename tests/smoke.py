"""Smoke test a freshly seeded Compose project. Standard-library host runner."""
import argparse
import json
import subprocess
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--project", required=True)
parser.add_argument("--env-file", default=".env")
parser.add_argument("--gateway", default="http://127.0.0.1:8080")
args = parser.parse_args()
compose = ["docker", "compose", "--env-file", args.env_file, "-p", args.project]


def check_gateway(path, expected, method="GET", upstream=None):
    request = Request(args.gateway + path, method=method)
    try:
        response = urlopen(request, timeout=4)
    except HTTPError as error:
        response = error
    with response:
        assert response.status == expected, (path, response.status, expected)
        body = json.load(response)
        if expected >= 400:
            assert response.headers.get_content_type() == "application/problem+json"
            assert {"type", "title", "status", "detail", "code", "request_id"} <= body.keys()
            assert body["status"] == expected
        if upstream:
            # Flask includes a request ID header, whereas the gateway's 404 does not.
            assert response.headers["X-Request-ID"]
            if expected >= 400:
                assert response.headers["X-Request-ID"] == body["request_id"]
        if expected == 401:
            assert response.headers["WWW-Authenticate"] == "Bearer"
    print(f"PASS Gateway {method} {path} -> {expected}", flush=True)


check_gateway("/healthz", 200)
hotel = "/api/v1/hotels/10000000-0000-4000-8000-000000000001"
room = "/api/v1/rooms/20000000-0000-4000-8000-000000000001"
booking = "/api/v1/bookings/22222222-2222-4222-8222-222222222222"
for method, path, status in (
    ("POST", "/api/v1/auth/register", 400), ("POST", "/api/v1/auth/token", 400),
    ("GET", "/api/v1/users/me", 401),
    ("GET", "/api/v1/hotels", 200), ("GET", hotel, 200),
    ("GET", hotel + "/rooms", 200), ("GET", room, 200),
    ("POST", "/api/v1/bookings", 401), ("GET", "/api/v1/bookings", 401),
    ("GET", booking, 401), ("PATCH", booking, 401),
    ("POST", "/api/v1/reviews", 401), ("GET", "/api/v1/reviews/me", 401), ("GET", hotel + "/reviews", 200),
    ("POST", "/api/v1/ai/searches", 400), ("GET", hotel + "/nearby-places", 200),
):
    check_gateway(path, status, method, upstream=True)

for path, method in (
    ("/internal/v1/availability/check", "POST"),
    ("/internal/v1/bookings/22222222-2222-4222-8222-222222222222/review-eligibility", "POST"),
    ("/internal/v1/rooms/20000000-0000-4000-8000-000000000001/booking-snapshot", "GET"),
    ("/internal%2fv1/availability/check", "POST"),
    ("/readyz", "GET"),
):
    check_gateway(path, 404, method)
check_gateway("/api/v1/hotels", 405, "POST", upstream=True)

source = (ROOT / "tests" / "service_probe.py").read_bytes()
for schema in ("auth", "hotel", "booking", "review", "ai"):
    subprocess.run([*compose, "exec", "-T", f"{schema}-service", "python", "-"],
                   input=source, cwd=ROOT, check=True)

sql = """
SELECT extname FROM pg_extension WHERE extname IN ('btree_gist', 'pgcrypto') ORDER BY extname;
SELECT version FROM migration_meta.versions ORDER BY version;
"""
result = subprocess.run(
    [*compose, "exec", "-T", "postgres", "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
     "-U", "postgres", "-d", "hotelgenie", "-c", sql],
    cwd=ROOT, check=True, text=True, capture_output=True,
)
assert result.stdout.splitlines() == [
    "btree_gist", "pgcrypto", "001_initial.sql", "003_booking_creation_response.sql",
    "004_booking_event_audit.sql", "005_booking_stream_retry.sql", "006_moderation_stream_retry.sql",
    "007_review_booking.sql",
], result.stdout
print("PASS migration ledger and PostgreSQL extensions btree_gist, pgcrypto")
