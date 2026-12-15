"""TV4 Week 15 Live Security Scenario Runner.

Supports two execution modes:
  --mode live --base-url http://127.0.0.1:8080   (against Docker Compose Gateway)
  --mode in-process                               (against real Flask apps + SQLite)

Security hygiene: NEVER prints passwords, raw JWTs, or Authorization headers.
"""
from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import secrets
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


class LiveTransport:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def request(self, service: str, method: str, path: str, body=None, token=None, idem_key=None):
        headers = {"Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if idem_key is not None:
            headers["Idempotency-Key"] = idem_key
        req = Request(
            self.base_url + path,
            method=method,
            headers=headers,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
        )
        try:
            resp = urlopen(req, timeout=10)
        except HTTPError as err:
            resp = err
        with resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw) if raw else {}
            except ValueError:
                parsed = {"raw": raw[:200]}
            return resp.status, dict(resp.headers.items()), parsed

    def pick_room_id(self) -> str:
        status, _, hotels = self.request("hotel", "GET", "/api/v1/hotels?per_page=10")
        if status != 200 or not hotels.get("data"):
            raise RuntimeError(f"Could not list hotels from {self.base_url} (HTTP {status})")
        hotel_id = hotels["data"][0]["id"]
        status, _, rooms = self.request("hotel", "GET", f"/api/v1/hotels/{hotel_id}/rooms?per_page=10")
        if status != 200 or not rooms.get("data"):
            raise RuntimeError(f"Could not list rooms for hotel {hotel_id} (HTTP {status})")
        return rooms["data"][0]["id"]


class InProcessTransport:
    def __init__(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from tests.test_w15_security import (  # noqa: PLC0415
            InProcessDB,
            KNOWN_HOTEL_ID,
            KNOWN_ROOM_ID,
            TEST_INTERNAL_SECRET,
            TEST_JWT_SECRET,
            _auth_tables,
            _booking_tables,
            _load_service_routes,
            _review_tables,
            create_service,
            InputError,
        )

        auth_routes = _load_service_routes("auth-service", "demo_auth")
        booking_routes = _load_service_routes("booking-service", "demo_booking")
        review_routes = _load_service_routes("review-service", "demo_review")

        def fake_room_snapshot(room_id):
            if room_id != KNOWN_ROOM_ID:
                raise InputError(404, "NOT_FOUND", "Room not found")
            return {
                "room_id": str(KNOWN_ROOM_ID),
                "hotel_id": str(KNOWN_HOTEL_ID),
                "active": True,
                "capacity": 2,
                "price_per_night_vnd": 1200000,
            }

        booking_routes.room_snapshot = fake_room_snapshot
        overrides = {
            "DATABASE_URL": "sqlite://",
            "REDIS_URL": "redis://127.0.0.1:6379/0",
            "JWT_SECRET": TEST_JWT_SECRET,
            "INTERNAL_JWT_SECRET": TEST_INTERNAL_SECRET,
        }
        auth_app = create_service("auth-service", "auth", {}, auth_routes.OPERATIONS, overrides)
        booking_app = create_service("booking-service", "booking", {}, booking_routes.OPERATIONS, overrides)
        review_app = create_service("review-service", "review", {}, review_routes.OPERATIONS, overrides)
        auth_app.extensions["data"] = InProcessDB(_auth_tables)
        booking_app.extensions["data"] = InProcessDB(_booking_tables)
        review_app.extensions["data"] = InProcessDB(_review_tables)

        self.clients = {
            "auth": auth_app.test_client(),
            "booking": booking_app.test_client(),
            "review": review_app.test_client(),
        }
        self._room_id = str(KNOWN_ROOM_ID)

    def request(self, service: str, method: str, path: str, body=None, token=None, idem_key=None):
        headers = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if idem_key is not None:
            headers["Idempotency-Key"] = idem_key
        resp = self.clients[service].open(path, method=method, json=body, headers=headers)
        return resp.status_code, dict(resp.headers.items()), resp.get_json(silent=True) or {}

    def pick_room_id(self) -> str:
        return self._room_id


def _header(headers: dict, name: str) -> str | None:
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return None


def run_scenario(transport, mode: str, base_url: str | None = None) -> dict:
    run_id = secrets.token_hex(4)
    email_a = f"sec-user-a-{run_id}@example.com"
    email_b = f"sec-user-b-{run_id}@example.com"
    pw_a = f"SecDemoA#{secrets.token_hex(6)}"
    pw_b = f"SecDemoB#{secrets.token_hex(6)}"

    steps = []

    def record(name: str, passed: bool, status: int, expected: int, code: str | None, request_id: str | None, note: str):
        steps.append({
            "step": name,
            "result": "PASS" if passed else "FAIL",
            "http_status": status,
            "expected_status": expected,
            "error_code": code,
            "request_id": request_id,
            "note": note,
        })

    # Step 1: Missing JWT on protected endpoint
    st, hdrs, body = transport.request("booking", "GET", "/api/v1/bookings")
    record(
        "1. Missing JWT -> GET /api/v1/bookings",
        st == 401 and body.get("code") == "UNAUTHORIZED" and _header(hdrs, "WWW-Authenticate") == "Bearer",
        st, 401, body.get("code"), _header(hdrs, "X-Request-ID"),
        "Rejected without Bearer token; WWW-Authenticate: Bearer present",
    )

    # Step 2: Tampered/invalid JWT on protected endpoint
    st, hdrs, body = transport.request("booking", "GET", "/api/v1/bookings", token="invalid.jwt.signature")
    record(
        "2. Invalid JWT -> GET /api/v1/bookings",
        st == 401 and body.get("code") == "UNAUTHORIZED",
        st, 401, body.get("code"), _header(hdrs, "X-Request-ID"),
        "Malformed/tampered JWT rejected (token redacted)",
    )

    # Step 3: Register & login User A and User B (credentials never printed)
    st_ra, _, user_a = transport.request("auth", "POST", "/api/v1/auth/register",
                                         {"email": email_a, "password": pw_a, "full_name": "Security User A"})
    st_ta, hdrs_ta, tok_a_body = transport.request("auth", "POST", "/api/v1/auth/token",
                                                   {"email": email_a, "password": pw_a})
    token_a = tok_a_body.get("access_token")
    record(
        "3. Register & authenticate User A",
        st_ra == 201 and st_ta == 200 and bool(token_a) and _header(hdrs_ta, "Cache-Control") == "no-store",
        st_ta, 200, None, _header(hdrs_ta, "X-Request-ID"),
        f"user_a_id={user_a.get('id')}, token=<REDACTED>, Cache-Control=no-store",
    )

    st_rb, _, user_b = transport.request("auth", "POST", "/api/v1/auth/register",
                                         {"email": email_b, "password": pw_b, "full_name": "Security User B"})
    st_tb, hdrs_tb, tok_b_body = transport.request("auth", "POST", "/api/v1/auth/token",
                                                   {"email": email_b, "password": pw_b})
    token_b = tok_b_body.get("access_token")
    record(
        "4. Register & authenticate User B",
        st_rb == 201 and st_tb == 200 and bool(token_b),
        st_tb, 200, None, _header(hdrs_tb, "X-Request-ID"),
        f"user_b_id={user_b.get('id')}, token=<REDACTED>",
    )

    # Step 5: User A creates a booking
    room_id = transport.pick_room_id()
    offset_days = 40 + (int(run_id, 16) % 120)
    check_in = (date.today() + timedelta(days=offset_days)).isoformat()
    check_out = (date.today() + timedelta(days=offset_days + 2)).isoformat()
    st, hdrs, booking_a = transport.request(
        "booking", "POST", "/api/v1/bookings",
        {"room_id": room_id, "check_in": check_in, "check_out": check_out, "guests": 2},
        token=token_a,
        idem_key=f"w15-sec-demo-{uuid4().hex[:12]}",
    )
    booking_id = booking_a.get("id")
    record(
        "5. User A creates booking -> POST /api/v1/bookings",
        st == 201 and bool(booking_id) and booking_a.get("user_id") == user_a.get("id"),
        st, 201, booking_a.get("code"), _header(hdrs, "X-Request-ID"),
        f"booking_id={booking_id}, owner=User A",
    )

    # Step 6: User A reads own booking -> 200
    st, hdrs, body = transport.request("booking", "GET", f"/api/v1/bookings/{booking_id}", token=token_a)
    record(
        "6. User A reads own booking -> GET /api/v1/bookings/{id}",
        st == 200 and body.get("id") == booking_id,
        st, 200, body.get("code"), _header(hdrs, "X-Request-ID"),
        "Owner access permitted",
    )

    # Step 7: User B attempts to read User A's booking -> 404 NOT_FOUND (contract-compliant IDOR protection)
    st, hdrs, body = transport.request("booking", "GET", f"/api/v1/bookings/{booking_id}", token=token_b)
    record(
        "7. User B reads User A's booking (IDOR check) -> GET /api/v1/bookings/{id}",
        st == 404 and body.get("code") == "NOT_FOUND",
        st, 404, body.get("code"), _header(hdrs, "X-Request-ID"),
        "Denied with 404 NOT_FOUND (not 403) to prevent booking ID enumeration",
    )

    # Step 8: User B attempts to cancel User A's booking -> 404 NOT_FOUND
    st, hdrs, body = transport.request(
        "booking", "PATCH", f"/api/v1/bookings/{booking_id}", {"status": "cancelled"}, token=token_b
    )
    record(
        "8. User B cancels User A's booking (IDOR write check) -> PATCH /api/v1/bookings/{id}",
        st == 404 and body.get("code") == "NOT_FOUND",
        st, 404, body.get("code"), _header(hdrs, "X-Request-ID"),
        "Cross-user cancellation blocked with 404 NOT_FOUND",
    )

    # Step 9: User B lists bookings -> User A's booking absent
    st, hdrs, body = transport.request("booking", "GET", "/api/v1/bookings", token=token_b)
    ids_b = [item.get("id") for item in body.get("data", [])]
    record(
        "9. User B lists own bookings -> GET /api/v1/bookings",
        st == 200 and booking_id not in ids_b,
        st, 200, body.get("code"), _header(hdrs, "X-Request-ID"),
        f"User B sees {len(ids_b)} bookings; User A booking_id absent",
    )

    # Step 10: Mass assignment attempt on register (role='admin') -> 400
    st, hdrs, body = transport.request(
        "auth", "POST", "/api/v1/auth/register",
        {"email": f"evil-{run_id}@example.com", "password": "StrongPass#2026", "full_name": "Evil", "role": "admin"},
    )
    record(
        "10. Mass assignment attempt (role='admin') -> POST /api/v1/auth/register",
        st == 400 and body.get("code") == "INVALID_REQUEST",
        st, 400, body.get("code"), _header(hdrs, "X-Request-ID"),
        "Unexpected field rejected by body_fields() exact-key validation",
    )

    passed_count = sum(1 for s in steps if s["result"] == "PASS")
    return {
        "mode": mode,
        "target": base_url or "in-process (real Flask services + SQLite)",
        "summary": {"passed": passed_count, "failed": len(steps) - passed_count, "total": len(steps)},
        "steps": steps,
    }


def main():
    parser = argparse.ArgumentParser(description="HotelGenie W15 TV4 Live Security Scenario")
    parser.add_argument("--mode", choices=("live", "in-process"), default="in-process")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--json-out", type=Path, default=None)
    args = parser.parse_args()

    transport = LiveTransport(args.base_url) if args.mode == "live" else InProcessTransport()
    report = run_scenario(transport, args.mode, args.base_url if args.mode == "live" else None)

    print(f"=== HotelGenie W15 Security Scenario ({report['mode']}) ===")
    print(f"Target: {report['target']}")
    for s in report["steps"]:
        print(f"[{s['result']}] {s['step']} -> HTTP {s['http_status']} (expected {s['expected_status']})"
              + (f" code={s['error_code']}" if s["error_code"] else "")
              + f" | {s['note']}")
    print(f"Summary: {report['summary']['passed']}/{report['summary']['total']} PASS")

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    raise SystemExit(0 if report["summary"]["failed"] == 0 else 1)


if __name__ == "__main__":
    main()
