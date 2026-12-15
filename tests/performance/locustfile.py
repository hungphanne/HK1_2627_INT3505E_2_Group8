"""Locust workload for HotelGenie TV3 performance testing.

Workload design:
  Task weights (total = 95):
    - list_hotels_catalog    (weight 25) -> 1 GET  /api/v1/hotels
    - list_hotels_avail      (weight 15) -> 1 GET  /api/v1/hotels [availability]
    - search_hotel_rooms     (weight 25) -> 1 GET  /api/v1/hotels/[id]/rooms [availability]
    - get_hotel_detail       (weight 20) -> 1 GET  /api/v1/hotels/[id]
    - get_room_detail        (weight  5) -> 1 GET  /api/v1/rooms/[id]
    - booking_create_cancel  (weight  5) -> 1 POST /api/v1/bookings + 1 PATCH /api/v1/bookings/[id]

  Expected HTTP request share (total = 100 HTTP calls per 95 task executions at 0% error):
    90% read (25 + 15 + 25 + 20 + 5 = 90) / 10% write (5 POST + 5 PATCH = 10).

Catalog discovery mode (`PERF_CATALOG_MODE`):
  - `auto` (default): discovers all active hotels, cities, and rooms via public GET APIs.
  - `seed`: uses the fixed 2-hotel / 8-room baseline seed IDs (to reproduce the baseline run).

No live Gemini or OSM calls are triggered by this suite.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
import itertools
import json
import os
from pathlib import Path
import random
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from locust import HttpUser, between, events, task

SEED_HOTELS = (
    {"id": "10000000-0000-4000-8000-000000000001", "city": "Hà Nội"},
    {"id": "10000000-0000-4000-8000-000000000002", "city": "Đà Nẵng"},
)

SEED_ROOMS = (
    {"id": "20000000-0000-4000-8000-000000000001", "hotel_id": SEED_HOTELS[0]["id"], "capacity": 2},
    {"id": "20000000-0000-4000-8000-000000000002", "hotel_id": SEED_HOTELS[0]["id"], "capacity": 4},
    {"id": "20000000-0000-4000-8000-000000000003", "hotel_id": SEED_HOTELS[1]["id"], "capacity": 2},
    {"id": "20000000-0000-4000-8000-000000000004", "hotel_id": SEED_HOTELS[0]["id"], "capacity": 2},
    {"id": "20000000-0000-4000-8000-000000000005", "hotel_id": SEED_HOTELS[0]["id"], "capacity": 1},
    {"id": "20000000-0000-4000-8000-000000000006", "hotel_id": SEED_HOTELS[1]["id"], "capacity": 4},
    {"id": "20000000-0000-4000-8000-000000000007", "hotel_id": SEED_HOTELS[1]["id"], "capacity": 2},
    {"id": "20000000-0000-4000-8000-000000000008", "hotel_id": SEED_HOTELS[1]["id"], "capacity": 3},
)

SEED_CITIES = ("Hà Nội", "Đà Nẵng")

EXPECTED_BUSINESS_CONFLICT_CODES = frozenset({
    "BOOKING_OVERLAP",
    "IDEMPOTENCY_KEY_REUSED",
    "CANCELLATION_CLOSED",
})

_WAIT_MIN = float(os.getenv("PERF_WAIT_MIN", "0.5"))
_WAIT_MAX = float(os.getenv("PERF_WAIT_MAX", "1.5"))
_REQUEST_TIMEOUT = float(os.getenv("PERF_REQUEST_TIMEOUT_SECONDS", "16.0"))
_AUTH_POOL_SIZE = max(1, int(os.getenv("PERF_AUTH_POOL_SIZE", "5")))
_DAY_OFFSET = max(2, int(os.getenv("PERF_DAY_OFFSET", "30")))
_ALLOW_EXPECTED_CONFLICT = os.getenv("PERF_ALLOW_EXPECTED_CONFLICT", "0") == "1"

_AUTH_LOCK = Lock()
_AUTH_TOKENS_BY_HOST: dict[str, list[str]] = {}
_USER_SEQ = itertools.count(0)

_CATALOG_LOCK = Lock()
_CATALOG_BY_KEY: dict[tuple[str, str], tuple[tuple[dict, ...], tuple[dict, ...], tuple[str, ...]]] = {}

_SLOT_LOCK = Lock()
_SLOT_COUNTER = itertools.count(0)

_TRACKER_LOCK = Lock()
_STATUS_COUNTS: Counter[tuple[str, int, str, str]] = Counter()


def _catalog_mode() -> str:
    mode = os.getenv("PERF_CATALOG_MODE", "auto").strip().lower()
    if mode not in ("auto", "seed"):
        raise ValueError(f"Unsupported PERF_CATALOG_MODE={mode!r}; expected 'auto' or 'seed'")
    return mode


def _verify_timezone() -> ZoneInfo:
    try:
        return ZoneInfo("Asia/Ho_Chi_Minh")
    except ZoneInfoNotFoundError as err:
        raise RuntimeError(
            "Timezone 'Asia/Ho_Chi_Minh' is unavailable (missing tzdata). "
            "Install dependencies with: pip install -r tests/performance/requirements.txt"
        ) from err


def _hotel_today():
    return datetime.now(_verify_timezone()).date()


def _record_outcome(name: str, status_code: int, category: str, problem_code: str = "") -> None:
    with _TRACKER_LOCK:
        _STATUS_COUNTS[(name, status_code, category, problem_code)] += 1


def _extract_problem_code(response) -> str:
    try:
        payload = response.json()
    except Exception:
        return ""
    if isinstance(payload, dict):
        code = payload.get("code")
        return str(code) if code is not None else ""
    return ""


def _parse_valid_booking_id(response) -> str | None:
    try:
        payload = response.json()
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    raw_id = payload.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None
    try:
        return str(UUID(raw_id))
    except (ValueError, AttributeError):
        return None


def _http_get_json(url: str) -> dict:
    req = Request(url, method="GET")
    try:
        with urlopen(req, timeout=10) as resp:
            if resp.status != 200:
                raise RuntimeError(f"GET {url} returned HTTP {resp.status}")
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        raise RuntimeError(f"GET {url} failed with HTTP {err.code}") from err
    except URLError as err:
        raise RuntimeError(f"Failed calling {url}: {err}") from err


def _discover_catalog(host: str) -> tuple[tuple[dict, ...], tuple[dict, ...], tuple[str, ...]]:
    base = host.rstrip("/")
    hotels: list[dict] = []
    page = 1
    while True:
        payload = _http_get_json(f"{base}/api/v1/hotels?page={page}&per_page=100")
        data = payload.get("data")
        if not isinstance(data, list):
            raise RuntimeError(f"Invalid hotel list response on page {page}")
        for item in data:
            if isinstance(item, dict) and item.get("id"):
                hotels.append({"id": str(item["id"]), "city": str(item.get("city") or "").strip()})
        pagination = payload.get("pagination") or {}
        total_pages = int(pagination.get("total_pages") or 1)
        if page >= total_pages or not data:
            break
        page += 1

    if not hotels:
        raise RuntimeError(f"Auto-discovery found 0 hotels at {base}/api/v1/hotels")

    rooms: list[dict] = []
    for hotel in hotels:
        r_page = 1
        while True:
            r_payload = _http_get_json(f"{base}/api/v1/hotels/{hotel['id']}/rooms?page={r_page}&per_page=100")
            r_data = r_payload.get("data")
            if not isinstance(r_data, list):
                raise RuntimeError(f"Invalid room list response for hotel {hotel['id']}")
            for room in r_data:
                if not isinstance(room, dict) or not room.get("id"):
                    continue
                if not room.get("active", True):
                    continue
                capacity = int(room.get("capacity") or 0)
                if capacity < 1:
                    continue
                rooms.append({
                    "id": str(room["id"]),
                    "hotel_id": str(room.get("hotel_id") or hotel["id"]),
                    "capacity": capacity,
                })
            r_pagination = r_payload.get("pagination") or {}
            r_total_pages = int(r_pagination.get("total_pages") or 1)
            if r_page >= r_total_pages or not r_data:
                break
            r_page += 1

    if not rooms:
        raise RuntimeError(f"Auto-discovery found 0 active rooms across {len(hotels)} hotels at {base}")

    hotels_sorted = tuple(sorted(hotels, key=lambda item: item["id"]))
    rooms_sorted = tuple(sorted(rooms, key=lambda item: item["id"]))
    cities = tuple(sorted({h["city"] for h in hotels_sorted if h["city"]}))
    return hotels_sorted, rooms_sorted, cities


def _ensure_catalog(host: str) -> tuple[tuple[dict, ...], tuple[dict, ...], tuple[str, ...]]:
    base = host.rstrip("/")
    mode = _catalog_mode()
    key = (base, mode)
    with _CATALOG_LOCK:
        cached = _CATALOG_BY_KEY.get(key)
        if cached is not None:
            return cached
        if mode == "seed":
            catalog = (SEED_HOTELS, SEED_ROOMS, SEED_CITIES)
        else:
            catalog = _discover_catalog(base)
        _CATALOG_BY_KEY[key] = catalog
        return catalog


def _http_json(url: str, payload: dict) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"raw": raw}
        return err.code, body
    except URLError as err:
        raise RuntimeError(f"Failed calling {url}: {err}") from err


def _ensure_auth_pool(host: str) -> list[str]:
    base = host.rstrip("/")
    with _AUTH_LOCK:
        existing = _AUTH_TOKENS_BY_HOST.get(base)
        if existing:
            return existing
        tokens: list[str] = []
        run_tag = uuid4().hex[:10]
        for idx in range(_AUTH_POOL_SIZE):
            email = f"perf-{run_tag}-{idx}@example.com"
            password = f"PerfPass!{run_tag}{idx}"
            reg_status, reg_body = _http_json(
                f"{base}/api/v1/auth/register",
                {"email": email, "password": password, "full_name": f"Perf User {idx}"},
            )
            if reg_status not in (201, 409):
                raise RuntimeError(f"Pre-test register failed ({reg_status}): {reg_body.get('code')}")
            tok_status, tok_body = _http_json(
                f"{base}/api/v1/auth/token",
                {"email": email, "password": password},
            )
            if tok_status != 200 or "access_token" not in tok_body:
                raise RuntimeError(f"Pre-test token failed ({tok_status}): {tok_body.get('code')}")
            tokens.append(tok_body["access_token"])
        _AUTH_TOKENS_BY_HOST[base] = tokens
        return tokens


def _allocate_unique_slot(rooms: tuple[dict, ...]) -> tuple[dict, str, str]:
    with _SLOT_LOCK:
        seq = next(_SLOT_COUNTER)
    room = rooms[seq % len(rooms)]
    day_shift = _DAY_OFFSET + (seq // len(rooms))
    start = _hotel_today() + timedelta(days=day_shift)
    end = start + timedelta(days=1)
    return room, start.isoformat(), end.isoformat()


@events.test_start.add_listener
def on_test_start(environment, **_kwargs):
    _verify_timezone()
    with _TRACKER_LOCK:
        _STATUS_COUNTS.clear()
    if environment.host:
        _ensure_catalog(environment.host)
        _ensure_auth_pool(environment.host)


@events.quitting.add_listener
def on_quitting(environment, **_kwargs):
    out_path = os.getenv("PERF_BREAKDOWN_PATH")
    if not out_path:
        return
    with _TRACKER_LOCK:
        rows = [
            {
                "endpoint": name,
                "status_code": status_code,
                "category": category,
                "problem_code": problem_code,
                "count": count,
            }
            for (name, status_code, category, problem_code), count in sorted(_STATUS_COUNTS.items())
        ]
    category_totals: Counter[str] = Counter()
    for row in rows:
        category_totals[row["category"]] += row["count"]

    mode = _catalog_mode()
    base = (environment.host or "").rstrip("/")
    with _CATALOG_LOCK:
        cached = _CATALOG_BY_KEY.get((base, mode))
    payload = {
        "host": environment.host,
        "catalog_mode": mode,
        "catalog_hotels_count": len(cached[0]) if cached else 0,
        "catalog_rooms_count": len(cached[1]) if cached else 0,
        "wait_time_seconds": [_WAIT_MIN, _WAIT_MAX],
        "day_offset": _DAY_OFFSET,
        "category_totals": dict(sorted(category_totals.items())),
        "breakdown": rows,
    }
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class HotelGenieUser(HttpUser):
    wait_time = between(_WAIT_MIN, _WAIT_MAX)

    def on_start(self):
        _verify_timezone()
        self._hotels, self._rooms, self._cities = _ensure_catalog(self.host)
        tokens = _ensure_auth_pool(self.host)
        idx = next(_USER_SEQ) % len(tokens)
        self._token = tokens[idx]
        self._run_tag = uuid4().hex[:8]

    def _auth_headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self._token}"}
        if extra:
            headers.update(extra)
        return headers

    def _handle_response(self, response, name: str, expected_statuses: tuple[int, ...]) -> bool:
        status = response.status_code or 0
        if status in expected_statuses:
            _record_outcome(name, status, "success")
            response.success()
            return True
        problem_code = _extract_problem_code(response) if status >= 400 else ""
        if status == 409 and problem_code in EXPECTED_BUSINESS_CONFLICT_CODES:
            _record_outcome(name, status, "expected_business_conflict", problem_code)
            if _ALLOW_EXPECTED_CONFLICT:
                response.success()
            else:
                response.failure(f"HTTP 409 ({problem_code})")
            return False
        if 400 <= status < 500:
            _record_outcome(name, status, "client_error", problem_code)
            response.failure(f"HTTP {status} ({problem_code or '4xx'})")
            return False
        _record_outcome(name, status, "system_error", problem_code or ("timeout_or_network" if status == 0 else "5xx"))
        response.failure(f"HTTP {status} ({problem_code or 'system_error'})")
        return False

    @task(25)
    def list_hotels_catalog(self):
        variant = random.randrange(4)
        if variant == 0:
            params = None
        elif variant in (1, 2) and self._cities:
            params = {"city": random.choice(self._cities)}
        else:
            params = {"sort": "-name", "page": 1, "per_page": 10}
        name = "GET /api/v1/hotels"
        with self.client.get(
            "/api/v1/hotels",
            params=params,
            name=name,
            timeout=_REQUEST_TIMEOUT,
            catch_response=True,
        ) as resp:
            self._handle_response(resp, name, (200,))

    @task(15)
    def list_hotels_availability(self):
        offset = random.randint(5, 20)
        start = _hotel_today() + timedelta(days=offset)
        end = start + timedelta(days=2)
        name = "GET /api/v1/hotels [availability]"
        with self.client.get(
            "/api/v1/hotels",
            params={
                "check_in": start.isoformat(),
                "check_out": end.isoformat(),
                "guests": 2,
            },
            name=name,
            timeout=_REQUEST_TIMEOUT,
            catch_response=True,
        ) as resp:
            self._handle_response(resp, name, (200,))

    @task(25)
    def search_hotel_rooms(self):
        hotel = random.choice(self._hotels)
        offset = random.randint(5, 20)
        start = _hotel_today() + timedelta(days=offset)
        end = start + timedelta(days=2)
        name = "GET /api/v1/hotels/[id]/rooms [availability]"
        with self.client.get(
            f"/api/v1/hotels/{hotel['id']}/rooms",
            params={
                "check_in": start.isoformat(),
                "check_out": end.isoformat(),
                "guests": random.choice((1, 2)),
                "max_price_vnd": 2000000,
            },
            name=name,
            timeout=_REQUEST_TIMEOUT,
            catch_response=True,
        ) as resp:
            self._handle_response(resp, name, (200,))

    @task(20)
    def get_hotel_detail(self):
        hotel = random.choice(self._hotels)
        name = "GET /api/v1/hotels/[id]"
        with self.client.get(
            f"/api/v1/hotels/{hotel['id']}",
            name=name,
            timeout=_REQUEST_TIMEOUT,
            catch_response=True,
        ) as resp:
            self._handle_response(resp, name, (200,))

    @task(5)
    def get_room_detail(self):
        room = random.choice(self._rooms)
        name = "GET /api/v1/rooms/[id]"
        with self.client.get(
            f"/api/v1/rooms/{room['id']}",
            name=name,
            timeout=_REQUEST_TIMEOUT,
            catch_response=True,
        ) as resp:
            self._handle_response(resp, name, (200,))

    @task(5)
    def booking_create_and_cancel(self):
        room, check_in, check_out = _allocate_unique_slot(self._rooms)
        guests = min(room["capacity"], 2)
        idem_key = f"perf-{self._run_tag}-{uuid4().hex}"
        create_name = "POST /api/v1/bookings"
        booking_id = None
        with self.client.post(
            "/api/v1/bookings",
            json={
                "room_id": room["id"],
                "check_in": check_in,
                "check_out": check_out,
                "guests": guests,
            },
            headers=self._auth_headers({"Idempotency-Key": idem_key}),
            name=create_name,
            timeout=_REQUEST_TIMEOUT,
            catch_response=True,
        ) as resp:
            if resp.status_code == 201:
                booking_id = _parse_valid_booking_id(resp)
                if booking_id is None:
                    _record_outcome(create_name, 201, "contract_error", "INVALID_BOOKING_ID")
                    resp.failure("HTTP 201 missing valid UUID booking id")
                else:
                    _record_outcome(create_name, 201, "success")
                    resp.success()
            else:
                self._handle_response(resp, create_name, (201,))

        if booking_id:
            cancel_name = "PATCH /api/v1/bookings/[id]"
            with self.client.patch(
                f"/api/v1/bookings/{booking_id}",
                json={"status": "cancelled"},
                headers=self._auth_headers(),
                name=cancel_name,
                timeout=_REQUEST_TIMEOUT,
                catch_response=True,
            ) as cancel_resp:
                self._handle_response(cancel_resp, cancel_name, (200,))
