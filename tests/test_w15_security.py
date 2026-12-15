"""TV4 Week 15 Automated Security Verification Suite (in-process Flask apps).

Exercises the real route handlers, JWT issuance/validation, password hashing,
ownership enforcement, and input validation of auth-service, booking-service,
and review-service without requiring Docker. Never prints or logs secrets/JWTs.
"""
from datetime import date, datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import sys
from uuid import UUID, uuid4

import jwt
import pytest
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Integer,
    JSON,
    MetaData,
    SmallInteger,
    String,
    Table,
    Text,
    Uuid,
    create_engine,
    event,
)
from sqlalchemy.orm import registry, sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]
SERVICES_DIR = ROOT / "services"
if str(SERVICES_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICES_DIR))

from shared.factory import create_service  # noqa: E402
from shared.security import issue_jwt  # noqa: E402
from shared.validation import InputError  # noqa: E402

TEST_JWT_SECRET = "w15-test-user-jwt-secret-key-at-least-32-bytes-0001"
TEST_INTERNAL_SECRET = "w15-test-internal-jwt-secret-key-at-least-32-bytes-0002"
KNOWN_HOTEL_ID = UUID("10000000-0000-4000-8000-000000000002")
KNOWN_ROOM_ID = UUID("20000000-0000-4000-8000-000000000002")


def _load_service_routes(service_dir: str, alias: str):
    """Load a service's app.api.routes module without polluting sys.modules['app']."""
    pkg_root = SERVICES_DIR / service_dir / "app"
    saved_modules = {
        name: sys.modules.pop(name)
        for name in list(sys.modules)
        if name == "app" or name.startswith("app.")
    }
    service_path = str(SERVICES_DIR / service_dir)
    added_path = service_path not in sys.path
    if added_path:
        sys.path.insert(0, service_path)
    try:
        if service_dir == "review-service":
            import app.api.routes as mod  # type: ignore
            return mod
        spec = importlib.util.spec_from_file_location(
            f"{alias}.routes", pkg_root / "api" / "routes.py"
        )
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)
        return mod
    finally:
        if added_path and service_path in sys.path:
            sys.path.remove(service_path)
        for name in list(sys.modules):
            if name == "app" or name.startswith("app."):
                del sys.modules[name]
        sys.modules.update(saved_modules)


class InProcessDB:
    """In-memory SQLite Database adapter matching services/shared/database.py."""

    def __init__(self, tables_builder):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def _register_pg_stubs(dbapi_conn, _conn_record):
            dbapi_conn.create_function("pg_advisory_xact_lock", 1, lambda _k: 1)
            dbapi_conn.create_function("pg_advisory_xact_lock", 2, lambda _ns, _k: 1)
            dbapi_conn.create_function("hashtext", 1, lambda s: hash(str(s)) & 0x7FFFFFFF)
            dbapi_conn.create_function("hashtextextended", 2, lambda s, seed: hash((str(s), seed)) & 0x7FFFFFFF)

        self.session = sessionmaker(self.engine)
        mapping = registry(metadata=MetaData())
        table_map = tables_builder(mapping.metadata)
        mapping.metadata.create_all(self.engine)
        self.orm = {}
        for model_name, tbl in table_map.items():
            cls = type(model_name, (), {"__module__": __name__})
            mapping.map_imperatively(cls, tbl)
            self.orm[model_name] = cls


def _auth_tables(md: MetaData):
    return {
        "User": Table(
            "users", md,
            Column("id", Uuid, primary_key=True, default=uuid4),
            Column("email", String(255), nullable=False, unique=True),
            Column("full_name", String(120), nullable=False),
            Column("password_hash", Text, nullable=False),
            Column("role", String(24), nullable=False, default="customer"),
            Column("active", Boolean, nullable=False, default=True),
            Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
            Column("updated_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
        ),
    }


def _booking_tables(md: MetaData):
    return {
        "Booking": Table(
            "bookings", md,
            Column("id", Uuid, primary_key=True, default=uuid4),
            Column("user_id", Uuid, nullable=False),
            Column("room_id", Uuid, nullable=False),
            Column("check_in", Date, nullable=False),
            Column("check_out", Date, nullable=False),
            Column("guests", SmallInteger, nullable=False),
            Column("price_per_night_vnd", BigInteger, nullable=False),
            Column("total_price_vnd", BigInteger, nullable=False),
            Column("status", String(24), nullable=False, default="confirmed"),
            Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
            Column("cancelled_at", DateTime(timezone=True), nullable=True),
        ),
        "IdempotencyKey": Table(
            "idempotency_keys", md,
            Column("user_id", Uuid, primary_key=True),
            Column("route", String(120), primary_key=True),
            Column("idempotency_key", String(128), primary_key=True),
            Column("request_hash", String(64), nullable=False),
            Column("booking_id", Uuid, nullable=True),
            Column("response_status", SmallInteger, nullable=True),
            Column("response_body", JSON, nullable=True),
            Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
        ),
        "Outbox": Table(
            "outbox", md,
            Column("id", Uuid, primary_key=True, default=uuid4),
            Column("event_type", String(100), nullable=False),
            Column("event_version", Integer, nullable=False, default=1),
            Column("aggregate_id", Uuid, nullable=False),
            Column("correlation_id", Uuid, nullable=False),
            Column("payload", JSON, nullable=False),
            Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
            Column("published_at", DateTime(timezone=True), nullable=True),
            Column("attempts", Integer, nullable=False, default=0),
            Column("last_error", Text, nullable=True),
        ),
    }


def _review_tables(md: MetaData):
    return {
        "Review": Table(
            "reviews", md,
            Column("id", Uuid, primary_key=True, default=uuid4),
            Column("user_id", Uuid, nullable=False),
            Column("hotel_id", Uuid, nullable=False),
            Column("rating", SmallInteger, nullable=False),
            Column("content", Text, nullable=False),
            Column("submission_version", Integer, nullable=False, default=1),
            Column("moderation_status", String(24), nullable=False, default="pending"),
            Column("sentiment", String(12), nullable=True),
            Column("moderation_reason", Text, nullable=True),
            Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
            Column("moderated_at", DateTime(timezone=True), nullable=True),
        ),
        "Outbox": Table(
            "outbox", md,
            Column("id", Uuid, primary_key=True, default=uuid4),
            Column("event_type", String(100), nullable=False),
            Column("event_version", Integer, nullable=False, default=1),
            Column("aggregate_id", Uuid, nullable=False),
            Column("correlation_id", Uuid, nullable=False),
            Column("payload", JSON, nullable=False),
            Column("created_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
            Column("published_at", DateTime(timezone=True), nullable=True),
            Column("attempts", Integer, nullable=False, default=0),
            Column("last_error", Text, nullable=True),
        ),
        "ProcessedEvent": Table(
            "processed_events", md,
            Column("consumer_name", String(100), primary_key=True),
            Column("event_id", Uuid, primary_key=True),
            Column("processed_at", DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)),
        ),
    }


@pytest.fixture()
def security_stack(monkeypatch):
    """Build real auth-service, booking-service, and review-service Flask apps."""
    auth_routes = _load_service_routes("auth-service", "w15_auth")
    booking_routes = _load_service_routes("booking-service", "w15_booking")
    review_routes = _load_service_routes("review-service", "w15_review")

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

    def fake_require_hotel(hotel_id):
        if hotel_id != KNOWN_HOTEL_ID:
            raise InputError(404, "NOT_FOUND", "Hotel not found")

    monkeypatch.setattr(booking_routes, "room_snapshot", fake_room_snapshot)
    monkeypatch.setattr(review_routes, "require_hotel", fake_require_hotel)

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

    return {
        "auth_app": auth_app,
        "booking_app": booking_app,
        "review_app": review_app,
        "auth": auth_app.test_client(),
        "booking": booking_app.test_client(),
        "review": review_app.test_client(),
    }


def _register_and_login(auth_client, email, password, full_name):
    reg = auth_client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": full_name},
    )
    assert reg.status_code == 201
    tok = auth_client.post(
        "/api/v1/auth/token",
        json={"email": email, "password": password},
    )
    assert tok.status_code == 200
    assert tok.headers.get("Cache-Control") == "no-store"
    return reg.get_json(), tok.get_json()["access_token"]


# ---------------------------------------------------------------------------
# 1. Password Hashing & Authentication Controls
# ---------------------------------------------------------------------------

def test_password_is_hashed_with_scrypt_and_never_returned(security_stack):
    auth = security_stack["auth"]
    user, _ = _register_and_login(auth, "alice@example.com", "StrongPass#2026", "Alice Nguyen")
    assert "password" not in user
    assert "password_hash" not in user

    db = security_stack["auth_app"].extensions["data"]
    with db.session() as session:
        stored = session.get(db.orm["User"], UUID(user["id"]))
        assert stored is not None
        assert stored.password_hash.startswith("scrypt:")
        assert "StrongPass#2026" not in stored.password_hash


def test_login_rejects_wrong_password_and_unknown_email_uniformly(security_stack):
    auth = security_stack["auth"]
    _register_and_login(auth, "alice@example.com", "StrongPass#2026", "Alice Nguyen")

    wrong_pw = auth.post("/api/v1/auth/token", json={"email": "alice@example.com", "password": "WrongPassword!"})
    unknown = auth.post("/api/v1/auth/token", json={"email": "nobody@example.com", "password": "WrongPassword!"})

    for resp in (wrong_pw, unknown):
        assert resp.status_code == 401
        assert resp.content_type == "application/problem+json"
        assert resp.headers.get("WWW-Authenticate") == "Bearer"
        body = resp.get_json()
        assert body["code"] == "INVALID_CREDENTIALS"
        assert body["detail"] == "Invalid email or password"
        assert "X-Request-ID" in resp.headers


# ---------------------------------------------------------------------------
# 2. Missing, Malformed, Tampered, Expired, Wrong-Issuer/Aud, and alg=none JWTs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("service_key,method,path,payload", [
    ("auth", "GET", "/api/v1/users/me", None),
    ("booking", "GET", "/api/v1/bookings", None),
    ("booking", "POST", "/api/v1/bookings", {"room_id": str(KNOWN_ROOM_ID), "check_in": "2027-01-10", "check_out": "2027-01-12", "guests": 1}),
    ("review", "POST", "/api/v1/reviews", {"hotel_id": str(KNOWN_HOTEL_ID), "rating": 5, "content": "Great stay"}),
])
def test_missing_and_invalid_jwt_returns_401_with_www_authenticate(security_stack, service_key, method, path, payload):
    client = security_stack[service_key]
    now = datetime.now(timezone.utc)
    sub = str(uuid4())

    expired_token = jwt.encode(
        {"iss": "hotelgenie", "aud": "hotelgenie-api", "sub": sub, "iat": now - timedelta(hours=2), "exp": now - timedelta(minutes=1)},
        TEST_JWT_SECRET, algorithm="HS256",
    )
    wrong_sig_token = jwt.encode(
        {"iss": "hotelgenie", "aud": "hotelgenie-api", "sub": sub, "iat": now, "exp": now + timedelta(minutes=15)},
        "completely-different-secret-key-32-bytes-long!!", algorithm="HS256",
    )
    wrong_aud_token = jwt.encode(
        {"iss": "hotelgenie", "aud": "other-service", "sub": sub, "iat": now, "exp": now + timedelta(minutes=15)},
        TEST_JWT_SECRET, algorithm="HS256",
    )
    wrong_iss_token = jwt.encode(
        {"iss": "evil-issuer", "aud": "hotelgenie-api", "sub": sub, "iat": now, "exp": now + timedelta(minutes=15)},
        TEST_JWT_SECRET, algorithm="HS256",
    )
    alg_none_token = jwt.encode(
        {"iss": "hotelgenie", "aud": "hotelgenie-api", "sub": sub, "iat": now, "exp": now + timedelta(minutes=15)},
        "", algorithm="none",
    )
    internal_token = jwt.encode(
        {"iss": "hotelgenie-internal", "aud": "booking-service", "sub": "hotel-service", "iat": now, "exp": now + timedelta(seconds=30)},
        TEST_INTERNAL_SECRET, algorithm="HS256",
    )

    cases = [
        ("missing", {}),
        ("malformed", {"Authorization": "Bearer not.a.jwt"}),
        ("expired", {"Authorization": f"Bearer {expired_token}"}),
        ("wrong_signature", {"Authorization": f"Bearer {wrong_sig_token}"}),
        ("wrong_audience", {"Authorization": f"Bearer {wrong_aud_token}"}),
        ("wrong_issuer", {"Authorization": f"Bearer {wrong_iss_token}"}),
        ("alg_none", {"Authorization": f"Bearer {alg_none_token}"}),
        ("internal_token_on_public_route", {"Authorization": f"Bearer {internal_token}"}),
    ]
    for label, headers in cases:
        req_headers = dict(headers)
        if path == "/api/v1/bookings" and method == "POST":
            req_headers["Idempotency-Key"] = f"idem-{label}-12345678"
        resp = client.open(path, method=method, json=payload, headers=req_headers)
        assert resp.status_code == 401, f"{label} on {method} {path} returned {resp.status_code}"
        assert resp.content_type == "application/problem+json"
        assert resp.headers.get("WWW-Authenticate") == "Bearer"
        assert resp.get_json()["code"] == "UNAUTHORIZED"


def test_user_jwt_rejected_on_internal_availability_endpoint(security_stack):
    _, user_token = _register_and_login(security_stack["auth"], "alice@example.com", "StrongPass#2026", "Alice")
    resp = security_stack["booking"].post(
        "/internal/v1/availability/check",
        json={"room_ids": [str(KNOWN_ROOM_ID)], "check_in": "2027-02-01", "check_out": "2027-02-03"},
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert resp.status_code == 401
    assert resp.get_json()["code"] == "UNAUTHORIZED"


# ---------------------------------------------------------------------------
# 3. Cross-User Ownership / IDOR Protection (User A vs User B)
# ---------------------------------------------------------------------------

def test_cross_user_booking_access_and_cancel_return_404_not_found(security_stack):
    user_a, token_a = _register_and_login(security_stack["auth"], "usera@example.com", "UserAPass#2026", "User A")
    user_b, token_b = _register_and_login(security_stack["auth"], "userb@example.com", "UserBPass#2026", "User B")

    check_in = (date.today() + timedelta(days=30)).isoformat()
    check_out = (date.today() + timedelta(days=32)).isoformat()

    # User A creates a booking.
    create_resp = security_stack["booking"].post(
        "/api/v1/bookings",
        json={"room_id": str(KNOWN_ROOM_ID), "check_in": check_in, "check_out": check_out, "guests": 2},
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "user-a-booking-key-001"},
    )
    assert create_resp.status_code == 201
    booking_a = create_resp.get_json()
    assert booking_a["user_id"] == user_a["id"]
    booking_id = booking_a["id"]

    # User A can read their own booking.
    get_a = security_stack["booking"].get(
        f"/api/v1/bookings/{booking_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert get_a.status_code == 200
    assert get_a.get_json()["id"] == booking_id

    # User B attempting to GET User A's booking MUST receive 404 NOT_FOUND (not 403, preventing enumeration).
    get_b = security_stack["booking"].get(
        f"/api/v1/bookings/{booking_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert get_b.status_code == 404
    assert get_b.content_type == "application/problem+json"
    assert get_b.get_json()["code"] == "NOT_FOUND"

    # User B attempting to PATCH/cancel User A's booking MUST receive 404 NOT_FOUND.
    cancel_b = security_stack["booking"].patch(
        f"/api/v1/bookings/{booking_id}",
        json={"status": "cancelled"},
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert cancel_b.status_code == 404
    assert cancel_b.content_type == "application/problem+json"
    assert cancel_b.get_json()["code"] == "NOT_FOUND"

    # User B's booking list MUST NOT contain User A's booking.
    list_b = security_stack["booking"].get(
        "/api/v1/bookings",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert list_b.status_code == 200
    assert list_b.get_json()["data"] == []
    assert list_b.get_json()["pagination"]["total"] == 0

    # Confirm User A's booking is still intact and confirmed.
    still_a = security_stack["booking"].get(
        f"/api/v1/bookings/{booking_id}",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert still_a.status_code == 200
    assert still_a.get_json()["status"] == "confirmed"
    assert user_a["id"] != user_b["id"]


# ---------------------------------------------------------------------------
# 4. Input Validation, Mass Assignment, Payload Size & Review Hygiene
# ---------------------------------------------------------------------------

def test_mass_assignment_and_invalid_inputs_rejected(security_stack):
    auth = security_stack["auth"]
    # Mass assignment attempt on register (injecting role='admin').
    extra_role = auth.post(
        "/api/v1/auth/register",
        json={"email": "admin@example.com", "password": "StrongPass#2026", "full_name": "Evil", "role": "admin"},
    )
    assert extra_role.status_code == 400
    assert extra_role.get_json()["code"] == "INVALID_REQUEST"

    # Weak password (< 8 chars) and invalid email on register.
    short_pw = auth.post(
        "/api/v1/auth/register",
        json={"email": "short@example.com", "password": "123", "full_name": "Short"},
    )
    assert short_pw.status_code == 422
    assert short_pw.get_json()["code"] == "INVALID_PASSWORD"

    bad_email = auth.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "StrongPass#2026", "full_name": "Bad Email"},
    )
    assert bad_email.status_code == 422
    assert bad_email.get_json()["code"] == "INVALID_EMAIL"

    _, token = _register_and_login(auth, "validator@example.com", "StrongPass#2026", "Validator")

    # Booking with injected user_id or boolean guests or SQLi-like UUID.
    injected_booking = security_stack["booking"].post(
        "/api/v1/bookings",
        json={"room_id": str(KNOWN_ROOM_ID), "check_in": "2027-03-01", "check_out": "2027-03-03", "guests": 1, "user_id": str(uuid4())},
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "idem-mass-assign-01"},
    )
    assert injected_booking.status_code == 400

    bool_guests = security_stack["booking"].post(
        "/api/v1/bookings",
        json={"room_id": str(KNOWN_ROOM_ID), "check_in": "2027-03-01", "check_out": "2027-03-03", "guests": True},
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "idem-bool-guests-01"},
    )
    assert bool_guests.status_code == 422
    assert bool_guests.get_json()["code"] == "INVALID_GUESTS"

    sqli_booking = security_stack["booking"].get(
        "/api/v1/bookings/' OR '1'='1",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert sqli_booking.status_code == 404
    assert sqli_booking.get_json()["code"] == "NOT_FOUND"

    # Review invalid rating, null-byte content, and mass-assigned moderation_status.
    bad_rating = security_stack["review"].post(
        "/api/v1/reviews",
        json={"hotel_id": str(KNOWN_HOTEL_ID), "rating": 6, "content": "Too high"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert bad_rating.status_code == 422
    assert bad_rating.get_json()["code"] == "INVALID_RATING"

    null_content = security_stack["review"].post(
        "/api/v1/reviews",
        json={"hotel_id": str(KNOWN_HOTEL_ID), "rating": 4, "content": "Hello\x00World"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert null_content.status_code == 422
    assert null_content.get_json()["code"] == "INVALID_CONTENT"

    injected_mod = security_stack["review"].post(
        "/api/v1/reviews",
        json={"hotel_id": str(KNOWN_HOTEL_ID), "rating": 5, "content": "Nice", "moderation_status": "approved"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert injected_mod.status_code == 400
    assert injected_mod.get_json()["code"] == "INVALID_REQUEST"


def test_oversized_payload_rejected_with_413(security_stack):
    _, token = _register_and_login(security_stack["auth"], "big@example.com", "StrongPass#2026", "Big Payload")
    huge = json.dumps({"hotel_id": str(KNOWN_HOTEL_ID), "rating": 5, "content": "A" * 70000})
    resp = security_stack["review"].post(
        "/api/v1/reviews",
        data=huge,
        content_type="application/json",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 413
    assert resp.content_type == "application/problem+json"


def test_request_id_is_server_generated_not_caller_supplied(security_stack):
    injected_id = "caller-spoofed-request-id-12345"
    resp = security_stack["auth"].get("/api/v1/users/me", headers={"X-Request-ID": injected_id})
    assert resp.status_code == 401
    returned_id = resp.headers.get("X-Request-ID")
    assert returned_id != injected_id
    UUID(returned_id)  # Must be a valid server-generated UUIDv4.


def test_short_jwt_secret_fails_fast_at_startup():
    auth_routes = _load_service_routes("auth-service", "w15_auth_short")
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        create_service(
            "auth-service", "auth", {}, auth_routes.OPERATIONS,
            {"DATABASE_URL": "sqlite://", "REDIS_URL": "redis://127.0.0.1:6379/0", "JWT_SECRET": "too-short"},
        )
