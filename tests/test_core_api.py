"""HTTP/SQL checks against a disposable, seeded Phase 2 Compose project."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from threading import Barrier
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError
from openapi_schema_validator import OAS30Validator
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "docs" / "contracts"
PROJECT = os.getenv("HOTELGENIE_TEST_PROJECT", "")
GATEWAY = os.getenv("HOTELGENIE_TEST_GATEWAY", "http://127.0.0.1:18084")
COMPOSE = ["docker", "compose", "--env-file", os.getenv("HOTELGENIE_TEST_ENV", ".env.phase2-core"),
           "-p", PROJECT]
pytestmark = pytest.mark.skipif(not PROJECT.startswith("hotelgenie-phase2-"),
                                reason="Set HOTELGENIE_TEST_PROJECT to an isolated Phase 2 project")
BASE = "/api/v1"
BOOKINGS = BASE + "/bookings"
HOTELS = BASE + "/hotels"
REGISTER = BASE + "/auth/register"
TOKEN = BASE + "/auth/token"
ME = BASE + "/users/me"
PATCH = {"status": "cancelled"}


def operations():
    result = []
    for name in ("public", "internal"):
        spec = yaml.safe_load((CONTRACTS / f"openapi-{name}.yaml").read_text(encoding="utf-8"))
        validator = OAS30Validator(spec, format_checker=OAS30Validator.FORMAT_CHECKER)
        for path, methods in spec["paths"].items():
            pattern = re.compile(re.sub(r"\{\w+\}", "[^/]+", path))
            for method, operation in methods.items():
                result.append((pattern, method.upper(), operation, validator))
    return result


OPERATIONS = operations()


def verify(method, path, status, response, content_type):
    for pattern, verb, operation, validator in OPERATIONS:
        if pattern.fullmatch(path.split("?")[0]) and method == verb:
            expected = operation["responses"][str(status)]["content"][content_type]["schema"]
            try:
                validator.evolve(schema=expected).validate(response)
            except ValidationError as error:
                # Validation errors can include the full response, including a JWT.
                pytest.fail(f"{method} {path.split('?')[0]} HTTP {status}: "
                            f"response violates the {error.validator} schema rule", pytrace=False)
            return
    raise AssertionError(f"No matching operation for {method} {path}")


def http(method, path, expected=200, body=None, token=None, key=None, code=None):
    headers = {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if key:
        headers["Idempotency-Key"] = key
    request = Request(GATEWAY + path, method=method, headers=headers,
                      data=json.dumps(body).encode() if body is not None else None)
    try:
        response = urlopen(request, timeout=12)
    except HTTPError as error:
        response = error
    with response:
        response_headers = response.headers
        result = json.load(response)
        assert response.status in (expected if isinstance(expected, tuple) else (expected,)), (
            method, path, response.status, result.get("code") if response.status >= 400 else None,
        )
        verify(method, path, response.status, result, response_headers.get_content_type())
        if code:
            assert result["code"] == code
        if response.status == 401:
            assert response_headers["WWW-Authenticate"] == "Bearer"
        print(f"HTTP {method} {path.split('?')[0]} -> {response.status}"
              + (f" {result['code']}" if response.status >= 400 else ""))
        return response.status, result, response_headers


def command(*args, source=None):
    result = subprocess.run([*COMPOSE, *args], cwd=ROOT, input=source, text=True, encoding="utf-8",
                            stdin=subprocess.DEVNULL if source is None else None,
                            capture_output=True, timeout=100)
    if result.returncode:
        pytest.fail(f"Compose command {args[:3]} failed (exit {result.returncode})")
    return result.stdout.strip()


@pytest.fixture(scope="session", autouse=True)
def verify_isolated_gateway():
    bound = command("port", "gateway", "8080")
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", bound) or GATEWAY != f"http://{bound}":
        pytest.fail("Test Gateway must match the selected isolated Compose project")


def restart_gateway_and_wait(token):
    command("restart", "gateway")
    gateway = urlsplit(GATEWAY)
    deadline = monotonic() + 20
    probes = (("/healthz", {}), (HOTELS + "?per_page=1", {}),
              (BOOKINGS + "?per_page=1", {"Authorization": f"Bearer {token}"}))
    for path, headers in probes:
        last_result = "no response"
        while (remaining := deadline - monotonic()) > 0:
            try:
                with closing(HTTPConnection(gateway.hostname, gateway.port,
                                            timeout=min(2, remaining))) as connection:
                    connection.request("GET", path, headers=headers)
                    status = connection.getresponse().status
            except (ConnectionResetError, ConnectionRefusedError, TimeoutError) as error:
                last_result = type(error).__name__
            else:
                if status == 200:
                    break
                last_result = f"HTTP {status}"
                if status not in (502, 503, 504):
                    pytest.fail(f"{PROJECT} Gateway readiness GET {path}: {last_result}",
                                pytrace=False)
            sleep(max(0, min(0.2, deadline - monotonic())))
        else:
            pytest.fail(f"{PROJECT} Gateway not ready after restart within 20s: "
                        f"GET {path}, last result {last_result}", pytrace=False)


def sql(statement):
    return command("exec", "-T", "postgres", "psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
                   "-U", "postgres", "-d", "hotelgenie", source=statement)


def stay(room, offset=10, nights=2):
    # A UUID-based booking is tied to seed returned by HTTP. Each test can cancel its own bookings.
    today = datetime.now(timezone(timedelta(hours=7))).date()
    start = today + timedelta(days=offset)
    return dict(room_id=room["id"], check_in=start.isoformat(),
                check_out=(start + timedelta(days=nights)).isoformat(), guests=2)


def date_query(booking):
    return f"check_in={booking['check_in']}&check_out={booking['check_out']}"


def new_account(email=None):
    return dict(email=email or f"qa-{uuid4().hex}@example.com", password=secrets.token_urlsafe(18),
                full_name="HotelGenie test user")


def login(account):
    _, result, headers = http("POST", TOKEN, body={k: account[k] for k in ("email", "password")})
    assert headers["Cache-Control"] == "no-store"
    return result["access_token"]


def pair(first, second):
    gate = Barrier(2)

    def run(callback):
        gate.wait(timeout=5)
        return callback()

    with ThreadPoolExecutor(max_workers=2) as executor:
        a = executor.submit(run, first)
        b = executor.submit(run, second)
        return a.result(), b.result()


@pytest.fixture
def account():
    data = new_account()
    _, user, _ = http("POST", REGISTER, 201, data)
    return user, login(data)


@pytest.fixture
def catalog():
    _, hotels, _ = http("GET", HOTELS)
    assert hotels["pagination"]["total"] == 2
    hotel = hotels["data"][0]
    _, rooms, _ = http("GET", f"{HOTELS}/{hotel['id']}/rooms?guests=2")
    return hotel, rooms["data"][0]


def event_rows(booking_id):
    return json.loads(sql(f"""
        SELECT coalesce(jsonb_agg(jsonb_build_object('event_id', id, 'event_type', event_type,
          'event_version', event_version, 'occurred_at', created_at, 'correlation_id', correlation_id,
          'producer', 'booking-service', 'payload', payload) ORDER BY created_at), '[]')
        FROM booking.outbox WHERE aggregate_id = '{UUID(booking_id)}' AND published_at IS NULL;
    """))


def check_events(booking_id, types):
    events = event_rows(booking_id)
    assert [event["event_type"] for event in events] == types
    assert len({event["event_id"] for event in events}) == len(events)
    for event in events:
        schema = json.loads((CONTRACTS / "events" / f"{event['event_type']}.schema.json").read_text(encoding="utf-8"))
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(event)
        assert event["payload"]["booking_id"] == booking_id
    print(f"PostgreSQL outbox: {types}; schema-valid, unpublished, unique IDs")
    return events


def test_authentication():
    data = new_account()
    normalized = data["email"]
    _, registered, _ = http("POST", REGISTER, 201, {**data, "email": f" {normalized.upper()} "})
    assert registered["email"] == normalized
    http("POST", REGISTER, 409, data, code="EMAIL_ALREADY_EXISTS")
    http("POST", REGISTER, 422, {**data, "email": "invalid"})
    http("POST", REGISTER, 422, {**data, "password": "short"})
    http("POST", REGISTER, 400, {"email": data["email"]})
    http("POST", TOKEN, 401, {"email": data["email"], "password": "wrong"}, code="INVALID_CREDENTIALS")
    token = login(data)
    _, profile, _ = http("GET", ME, token=token)
    assert profile == registered
    http("GET", ME, 401)
    http("GET", ME, 401, token="invalid")
    expired = command("exec", "-T", "auth-service", "python", "-", source=f"""
from wsgi import app
from shared.security import issue_jwt
with app.app_context():
    print(issue_jwt("{UUID(registered['id'])}", lifetime=-5))
""")
    http("GET", ME, 401, token=expired)
    assert sql(f"SELECT starts_with(password_hash, 'scrypt:') FROM auth.users WHERE id='{UUID(registered['id'])}';") == "t"


def test_concurrent_duplicate_email():
    data = new_account()

    def register():
        return http("POST", REGISTER, (201, 409), data)[0]

    assert sorted(pair(register, register)) == [201, 409]


def test_catalog_and_filters(catalog):
    hotel, room = catalog
    assert http("GET", f"{HOTELS}/{hotel['id']}")[1] == hotel
    assert http("GET", f"{BASE}/rooms/{room['id']}")[1] == room
    http("GET", f"{HOTELS}/{uuid4()}", 404)
    http("GET", f"{BASE}/rooms/{uuid4()}", 404)
    http("GET", f"{HOTELS}/{uuid4()}/rooms", 404)
    endpoint = f"{HOTELS}/{hotel['id']}/rooms"
    result = http("GET", endpoint + "?guests=2&per_page=1")[1]
    assert result["data"] == [room] and result["pagination"]["total"] > 1
    next_page = http("GET", endpoint + "?guests=2&per_page=1&page=2")[1]
    assert next_page["data"] != result["data"]
    assert next_page["pagination"]["total"] == result["pagination"]["total"]
    query = f"city={quote(hotel['city'])}&guests=2&sort=-city&per_page=1"
    assert http("GET", HOTELS + "?" + query)[1]["data"] == [hotel]
    assert http("GET", HOTELS + "?city=nonexistent")[1]["data"] == []
    assert http("GET", endpoint + f"?guests=2&max_price_vnd={room['price_per_night_vnd']}")[1]["data"] == [room]
    for suffix in ("?check_in=2027-01-01", "?per_page=101", "?guests=0", "?sort=random",
                   "?page=1&page=2", "?max_price_vnd=-1"):
        http("GET", HOTELS + suffix, 400)
    http("GET", HOTELS + "?min_price_vnd=500&max_price_vnd=1", 422)
    http("GET", endpoint + "?min_price_vnd=500&max_price_vnd=1", 400)


def test_gateway_end_to_end(catalog):
    credentials = [new_account(), new_account()]
    users = [http("POST", REGISTER, 201, data)[1] for data in credentials]
    token = login(credentials[0])
    _, profile, _ = http("GET", ME, token=token)
    assert profile == users[0]
    hotel, room = catalog
    request_body = stay(room)
    dates = date_query(request_body)
    query = f"{HOTELS}/{hotel['id']}/rooms?guests=2&per_page=1&{dates}"
    assert http("GET", HOTELS + "?" + dates)[1]["pagination"]["total"] == 2
    before = http("GET", query)[1]
    assert before["data"] == [room]
    key = str(uuid4())
    _, created, headers = http("POST", BOOKINGS, 201, request_body, token, key)
    assert headers["Location"] == f"{BOOKINGS}/{created['id']}"
    assert created["user_id"] == users[0]["id"] and created["status"] == "confirmed"
    assert created["total_price_vnd"] == 2 * room["price_per_night_vnd"]
    assert sql(f"""
        SELECT price_per_night_vnd, total_price_vnd, status FROM booking.bookings
        WHERE id='{UUID(created['id'])}' AND user_id='{UUID(users[0]['id'])}';
    """) == f"{room['price_per_night_vnd']}|{created['total_price_vnd']}|confirmed"
    print("PostgreSQL booking row: owner, price snapshot, total and confirmed status match")
    original_events = check_events(created["id"], ["booking.created"])
    path = headers["Location"]
    _, fetched, _ = http("GET", path, token=token)
    assert fetched == created
    _, page, _ = http("GET", BOOKINGS + "?page=1&per_page=1", token=token)
    assert page["data"] == [created]
    http("GET", BOOKINGS + "?page=0", 400, token=token)

    def replay():
        equivalent = {**request_body, "room_id": room["id"].upper()}
        _, response, replay_headers = http("POST", BOOKINGS, 201, equivalent, token, key)
        assert response == created and replay_headers["Location"] == path
        assert replay_headers["Idempotent-Replayed"] == "true"

    replay()
    http("POST", BOOKINGS, 409, {**request_body, "guests": 1}, token, key, "IDEMPOTENCY_KEY_REUSED")
    conflict_key = str(uuid4())
    http("POST", BOOKINGS, 409, request_body, token, conflict_key, "BOOKING_OVERLAP")
    assert sql(f"""
        SELECT (SELECT count(*) FROM booking.bookings WHERE user_id='{UUID(users[0]['id'])}'),
               (SELECT count(*) FROM booking.idempotency_keys WHERE user_id='{UUID(users[0]['id'])}');
    """) == "1|1"
    hidden = http("GET", query)[1]
    assert hidden["pagination"]["total"] == before["pagination"]["total"] - 1
    assert hidden["data"] and hidden["data"] != [room]
    second = login(credentials[1])
    http("GET", path, 404, token=second)
    http("PATCH", path, 404, PATCH, second)
    _, second_bookings, _ = http("GET", BOOKINGS, token=second)
    assert second_bookings["data"] == []
    cancelled = http("PATCH", path, body=PATCH, token=token)[1]
    assert cancelled == {**created, "status": "cancelled"}
    _, repeated_cancel, _ = http("PATCH", path, body=PATCH, token=token)
    assert repeated_cancel == cancelled
    assert http("GET", query)[1] == before
    replay()
    assert check_events(created["id"], ["booking.created", "booking.cancelled"])[0] == original_events[0]
    adjacent = http("POST", BOOKINGS, 201, stay(room, offset=12), token, str(uuid4()))[1]
    # Keep a confirmed neighbor while recreating the released interval.
    replacement = http("POST", BOOKINGS, 201, request_body, second, key)[1]
    assert replacement["id"] != created["id"] and replacement["user_id"] == users[1]["id"]
    http("PATCH", f"{BOOKINGS}/{adjacent['id']}", body=PATCH, token=token)
    http("PATCH", f"{BOOKINGS}/{replacement['id']}", body=PATCH, token=second)


@pytest.mark.parametrize(("query", "expected"), [
    pytest.param("", 20, id="default"),
    pytest.param("?per_page=1", 1, id="minimum"),
    pytest.param("?per_page=100", 100, id="maximum"),
    pytest.param("?per_page=101", None, id="above-maximum"),
    pytest.param("?per_page=0", None, id="zero"),
    pytest.param("?per_page=-1", None, id="negative"),
    pytest.param("?per_page=1.5", None, id="non-integer"),
])
def test_booking_list_per_page(account, query, expected):
    _, token = account
    if expected is None:
        _, problem, headers = http("GET", BOOKINGS + query, 400, token=token,
                                   code="INVALID_REQUEST")
        assert headers.get_content_type() == "application/problem+json"
        assert problem["status"] == 400
    else:
        _, result, _ = http("GET", BOOKINGS + query, token=token)
        assert result["pagination"] == {
            "page": 1, "per_page": expected, "total": 0, "total_pages": 0,
        }
        assert result["data"] == []


def test_invalid_booking_and_cancellation_cutoff(catalog, account):
    _, room = catalog
    _, token = account
    body = stay(room, offset=20)
    http("POST", BOOKINGS, 401, body, key=str(uuid4()))
    http("POST", BOOKINGS, 400, body, token)
    http("POST", BOOKINGS, 400, {**body, "total_price_vnd": 1}, token, str(uuid4()))
    http("POST", BOOKINGS, 422, {**body, "check_out": body["check_in"]}, token, str(uuid4()), "INVALID_DATE_RANGE")
    http("POST", BOOKINGS, 422, {**body, "guests": room["capacity"] + 1}, token, str(uuid4()), "CAPACITY_EXCEEDED")
    http("POST", BOOKINGS, 422, stay(room, offset=-1), token, str(uuid4()), "PAST_CHECK_IN")
    http("POST", BOOKINGS, 404, {**body, "room_id": str(uuid4())}, token, str(uuid4()))
    room_id = UUID(room["id"])
    sql(f"UPDATE hotel.rooms SET active=false WHERE id='{room_id}';")
    try:
        http("GET", f"{BASE}/rooms/{room_id}", 404)
        http("POST", BOOKINGS, 422, body, token, str(uuid4()), "ROOM_INACTIVE")
    finally:
        sql(f"UPDATE hotel.rooms SET active=true WHERE id='{room_id}';")
    created = http("POST", BOOKINGS, 201, body, token, str(uuid4()))[1]
    booking_id = UUID(created["id"])
    today = stay(room, offset=0)
    sql(f"""
        UPDATE booking.bookings SET check_in='{today['check_in']}', check_out='{today['check_out']}'
        WHERE id='{booking_id}';
    """)
    try:
        http("PATCH", f"{BOOKINGS}/{booking_id}", 409, PATCH, token, code="CANCELLATION_CLOSED")
        check_events(created["id"], ["booking.created"])
    finally:
        sql(f"""
            UPDATE booking.bookings SET check_in='{body['check_in']}', check_out='{body['check_out']}'
            WHERE id='{booking_id}';
        """)
        http("PATCH", f"{BOOKINGS}/{booking_id}", body=PATCH, token=token)


@pytest.mark.parametrize("same_key", [False, True], ids=["overlap", "same_key"])
def test_postgresql_concurrent_booking(catalog, account, same_key):
    _, room = catalog
    user, token = account
    body = stay(room, offset=30)
    key = str(uuid4())
    alternate = key if same_key else str(uuid4())

    def book(idempotency_key):
        return http("POST", BOOKINGS, (201, 409), body, token, idempotency_key)

    results = sorted(pair(lambda: book(key), lambda: book(alternate)), key=lambda value: value[0])
    created = results[0][1]
    if same_key:
        assert [result[0] for result in results] == [201, 201]
        assert all(result[1] == created for result in results)
        assert sum(result[2].get("Idempotent-Replayed") == "true" for result in results) == 1
    else:
        assert [result[0] for result in results] == [201, 409]
        assert results[1][1]["code"] == "BOOKING_OVERLAP"
    assert sql(f"""
        SELECT (SELECT count(*) FROM booking.bookings WHERE user_id='{UUID(user['id'])}' AND status='confirmed'),
               (SELECT count(*) FROM booking.idempotency_keys WHERE user_id='{UUID(user['id'])}');
    """) == "1|1"
    check_events(created["id"], ["booking.created"])
    print(f"Concurrent PostgreSQL requests: statuses={[result[0] for result in results]}, bookings=1, keys=1")
    http("PATCH", f"{BOOKINGS}/{created['id']}", body=PATCH, token=token)


@pytest.mark.parametrize("users", [1, 10])
@pytest.mark.parametrize("round_no", range(1, 4))
def test_booking_contention(catalog, users, round_no):
    _, room = catalog
    body = stay(room, offset=100 + 10 * users + 3 * round_no)
    accounts = []
    for _ in range(users):
        data = new_account()
        _, user, _ = http("POST", REGISTER, 201, data)
        accounts.append((UUID(user["id"]), login(data)))
    keys = [str(uuid4()) for _ in range(10)]
    gate = Barrier(10)

    def book(i):
        gate.wait(timeout=5)
        return http("POST", BOOKINGS, (201, 409, 500), body, accounts[i % users][1], keys[i])

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(book, range(10)))
    statuses = [status for status, _, _ in results]
    print(f"users={users} round={round_no} statuses={statuses}")
    assert statuses.count(201) == 1
    winner = statuses.index(201)
    created = results[winner][1]
    token = accounts[winner % users][1]
    _, replay, headers = http("POST", BOOKINGS, 201, body, token, keys[winner])
    assert replay == created and headers.get("Idempotent-Replayed") == "true"
    ids = ",".join(f"'{uid}'" for uid, _ in accounts)
    counts = sql(f"""
        SELECT (SELECT count(*) FROM booking.bookings WHERE user_id IN ({ids})),
               (SELECT count(*) FROM booking.idempotency_keys WHERE user_id IN ({ids})),
               (SELECT count(*) FROM booking.outbox WHERE payload->>'user_id' IN ({ids}));
    """)
    print(f"bookings|keys|events={counts}")
    assert counts == "1|1|1"
    check_events(created["id"], ["booking.created"])
    http("PATCH", f"{BOOKINGS}/{created['id']}", body=PATCH, token=token)
    assert statuses.count(409) == 9
    assert all(result["code"] == "BOOKING_OVERLAP" for status, result, _ in results if status == 409)


def test_concurrent_independent_bookings(catalog, account):
    hotel, room = catalog
    _, token = account
    _, rooms, _ = http("GET", f"{HOTELS}/{hotel['id']}/rooms?guests=2")
    other = next(item for item in rooms["data"] if item["id"] != room["id"])

    def book(target, offset):
        return http("POST", BOOKINGS, 201, stay(target, offset), token, str(uuid4()))[1]

    adjacent = pair(lambda: book(room, 60), lambda: book(room, 62))
    separate = pair(lambda: book(room, 70), lambda: book(other, 70))
    for created in (*adjacent, *separate):
        http("PATCH", f"{BOOKINGS}/{created['id']}", body=PATCH, token=token)


def test_transaction_rolls_back_if_outbox_fails(catalog, account):
    _, room = catalog
    user, token = account
    user_id = UUID(user["id"])
    body, key = stay(room, offset=45), str(uuid4())
    sql(f"""
        CREATE FUNCTION booking.phase2_reject_event() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.payload->>'user_id' = '{user_id}' THEN RAISE EXCEPTION 'Phase 2 test injection'; END IF;
          RETURN NEW;
        END; $$;
        CREATE TRIGGER phase2_reject_event BEFORE INSERT ON booking.outbox
        FOR EACH ROW EXECUTE FUNCTION booking.phase2_reject_event();
    """)
    try:
        http("POST", BOOKINGS, 500, body, token, key, "INTERNAL_ERROR")
        assert sql(f"""
            SELECT (SELECT count(*) FROM booking.bookings WHERE user_id='{user_id}'),
                   (SELECT count(*) FROM booking.idempotency_keys WHERE user_id='{user_id}'),
                   (SELECT count(*) FROM booking.outbox WHERE payload->>'user_id'='{user_id}');
        """) == "0|0|0"
        print("Injected outbox insert failure: bookings=0, keys=0, outbox=0 after rollback")
    finally:
        sql("DROP TRIGGER phase2_reject_event ON booking.outbox; DROP FUNCTION booking.phase2_reject_event();")
    created = http("POST", BOOKINGS, 201, body, token, key)[1]
    _, cancelled, _ = http("PATCH", f"{BOOKINGS}/{created['id']}", body=PATCH, token=token)
    assert cancelled["status"] == "cancelled"
    check_events(created["id"], ["booking.created", "booking.cancelled"])


def test_internal_operations_and_dependency_failures(catalog, account):
    hotel, room = catalog
    _, token = account
    booking = stay(room, offset=55)
    snapshot_path = f"/internal/v1/rooms/{room['id']}/booking-snapshot"
    availability_path = "/internal/v1/availability/check"

    def internal(service, method, path, body=None):
        result = command("exec", "-T", f"{service}-service", "python", "-", source=f"""
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from wsgi import app
from shared.security import issue_jwt
with app.app_context():
    token = issue_jwt({"booking-service" if service == "hotel" else "hotel-service"!r},
                      audience=app.name, lifetime=30, internal=True)
headers = {{"Authorization": f"Bearer {{token}}", "Content-Type": "application/json"}}
for authorized in (False, True):
    if not authorized:
        active_headers = {{"Content-Type": "application/json"}}
    else:
        active_headers = headers
    request = Request("http://127.0.0.1:8000" + {path!r}, method={method!r}, headers=active_headers,
                      data=json.dumps({body!r}).encode() if {body is not None!r} else None)
    try:
        response = urlopen(request, timeout=4)
    except HTTPError as error:
        response = error
    print(json.dumps([response.status, json.load(response), response.headers.get_content_type()]))
""")
        responses = [json.loads(line) for line in result.splitlines()]
        assert [entry[0] for entry in responses] == [401, 200]
        for status, data, content_type in responses:
            verify(method, path, status, data, content_type)
            print(f"Internal HTTP {method} {path} -> {status}")
        return responses[1][1]

    snapshot = internal("hotel", "GET", snapshot_path)
    assert snapshot["room_id"] == room["id"] and snapshot["price_per_night_vnd"] == room["price_per_night_vnd"]
    result = internal("booking", "POST", availability_path, dict(room_ids=[room["id"]],
                      check_in=booking["check_in"], check_out=booking["check_out"]))
    assert result["available_room_ids"] == [room["id"]]
    print(command("exec", "-T", "booking-service", "python", "-", source="""
from unittest.mock import MagicMock, patch
from uuid import uuid4
from wsgi import app
from shared.internal import room_snapshot
from shared.validation import InputError

with app.app_context(), patch("shared.internal.http.client.HTTPConnection") as transport:
    response = MagicMock(status=200)
    response.headers.get_content_type.return_value = "application/json"
    response.read.return_value = b"null"
    transport.return_value.getresponse.return_value = response
    try:
        room_snapshot(uuid4())
    except InputError as error:
        assert error.status == 503 and error.code == "DEPENDENCY_UNAVAILABLE"
    else:
        raise AssertionError("Malformed room snapshot was accepted")
print("PASS malformed HTTP 200 room snapshot maps to 503")
"""))
    key = str(uuid4())
    command("stop", "booking-service")
    try:
        http("GET", f"{HOTELS}/{hotel['id']}/rooms?{date_query(booking)}", 503, code="DEPENDENCY_UNAVAILABLE")
    finally:
        command("up", "-d", "--wait", "--wait-timeout", "45", "booking-service")
    restart_gateway_and_wait(token)
    command("stop", "hotel-service")
    try:
        http("POST", BOOKINGS, 503, booking, token, key, "DEPENDENCY_UNAVAILABLE")
    finally:
        command("up", "-d", "--wait", "--wait-timeout", "45", "hotel-service")
    restart_gateway_and_wait(token)
    created = http("POST", BOOKINGS, 201, booking, token, key)[1]
    http("PATCH", f"{BOOKINGS}/{created['id']}", body=PATCH, token=token)
