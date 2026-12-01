"""Run inside a service container with the real runtime identity."""
import os
from datetime import UTC, datetime
from urllib.request import urlopen
import json
from uuid import uuid4

import jwt
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from wsgi import app

SCHEMAS = ("auth", "hotel", "booking", "review", "ai", "migration_meta")
TABLES = ("users", "hotels", "bookings", "reviews", "outbox", "versions")


def check_permissions(data):
    with data.engine.connect() as connection:
        assert connection.scalar(text("SELECT current_user")) == f"hg_{data.schema}"
        assert not connection.scalar(text("SELECT has_database_privilege(current_database(), 'CREATE')"))
        for schema, table in zip(SCHEMAS, TABLES):
            access = connection.scalar(text("SELECT has_schema_privilege(:schema, 'USAGE')"),
                                       {"schema": schema})
            assert access == (schema == data.schema), schema
            assert not connection.scalar(text("SELECT has_schema_privilege(:schema, 'CREATE')"),
                                         {"schema": schema})
            if schema != data.schema:
                try:
                    with connection.begin_nested():
                        connection.exec_driver_sql(f"SELECT 1 FROM {schema}.{table} LIMIT 0")
                except DBAPIError as error:
                    assert error.orig.sqlstate == "42501"
                else:
                    raise AssertionError(f"Unexpected SQL access to {schema}.{table}")
        for table in data.models.values():
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert connection.scalar(text(
                    "SELECT has_table_privilege(:table, :privilege)"
                ), {"table": f"{data.schema}.{table}", "privilege": privilege})
    print(f"PASS {data.schema}: own schema DML, cross-schema queries denied, no CREATE")


def check_booking_constraint(data):
    query = text("""
        INSERT INTO booking.bookings (user_id, room_id, check_in, check_out, guests,
            price_per_night_vnd, total_price_vnd, status, cancelled_at)
        VALUES (:user_id, :room_id, :start, :finish, 2, 100, 200,
            :status, :cancelled_at)
    """)
    ids = {"user_id": uuid4(), "room_id": uuid4()}
    with data.engine.connect() as connection:
        options = {**ids, "start": "2099-01-01", "finish": "2099-01-03", "status": "confirmed", "cancelled_at": None}
        connection.execute(query, options)
        try:
            with connection.begin_nested():
                connection.execute(query, options)
        except DBAPIError as error:
            assert error.orig.sqlstate == "23P01"
            assert error.orig.diag.constraint_name == "no_overlapping_confirmed_booking"
        else:
            raise AssertionError("Overlapping confirmed booking was accepted")
        connection.execute(query, {**options, "start": "2099-01-03", "finish": "2099-01-05"})
        connection.execute(query, {**options, "status": "cancelled", "cancelled_at": datetime.now(UTC)})
        connection.rollback()
    print("PASS booking constraint: overlap SQLSTATE 23P01; adjacent and cancelled allowed")


def check_security(client, schema):
    settings = {
        "auth": ("GET", "/api/v1/users/me", "user", "hotelgenie-api"),
        "booking": ("POST", "/internal/v1/availability/check", "hotel-service", "booking-service"),
        "hotel": ("GET", "/internal/v1/rooms/20000000-0000-4000-8000-000000000001/booking-snapshot",
                  "booking-service", "hotel-service"),
        "review": ("POST", "/api/v1/reviews", "user", "hotelgenie-api"),
    }
    if schema not in settings:
        return
    import time

    method, route, identity, audience = settings[schema]
    internal = identity != "user"
    secret = os.environ["INTERNAL_JWT_SECRET" if internal else "JWT_SECRET"]
    claims = {"sub": identity if internal else str(uuid4()),
              "iss": "hotelgenie-internal" if internal else "hotelgenie",
              "aud": audience, "exp": int(time.time()) + 300}

    def call(values, key=secret):
        token = jwt.encode(values, key, algorithm="HS256")
        return client.open(route, method=method, headers={"Authorization": f"Bearer {token}"})

    missing = client.open(route, method=method)
    assert missing.status_code == 401 and missing.mimetype == "application/problem+json"
    assert call(claims, secret + "different").status_code == 401
    assert call({**claims, "aud": "wrong-audience"}).status_code == 401
    assert call({**claims, "exp": 0}).status_code == 401
    expected = {"auth": 401, "booking": 400, "hotel": 200, "review": 400}
    if internal:
        assert call({**claims, "sub": "unrelated-service"}).status_code == 401
    assert call(claims).status_code == expected[schema]
    print(f"PASS {schema}: missing, wrong signature/audience and expired JWT rejected; valid JWT reaches handler")


data = app.extensions["data"]
client = app.test_client()
with urlopen("http://127.0.0.1:8000/healthz", timeout=4) as response:
    assert json.load(response) == {"status": "ok", "service": f"{data.schema}-service"}
with urlopen("http://127.0.0.1:8000/readyz", timeout=4) as response:
    assert json.load(response) == {"status": "ready", "service": f"{data.schema}-service"}
models = data.map_models()
assert models.keys() == data.models.keys()
with data.session() as session:
    for model in models.values():
        session.execute(select(model).limit(0))
print(f"PASS {data.schema}: health + readiness, {len(models)} mapped tables")
check_permissions(data)
check_security(client, data.schema)

if data.schema == "hotel":
    with data.session() as session:
        hotels = session.scalar(select(func.count()).select_from(models["Hotel"]))
        rooms = session.scalar(select(func.count()).select_from(models["Room"]))
        assert hotels == 2 and rooms == 8, (hotels, rooms)
    print("PASS seeded catalog: 2 hotels, 8 rooms")
elif data.schema == "booking":
    check_booking_constraint(data)
elif data.schema == "ai":
    redis = app.extensions["redis"]
    key = f"phase1-smoke:{uuid4()}"
    try:
        redis.xadd(key, {"check": "phase1"})
        redis.expire(key, 30)
        assert redis.xlen(key) == 1
    finally:
        redis.delete(key)
    print("PASS Redis Streams XADD/XLEN on an isolated test key")
