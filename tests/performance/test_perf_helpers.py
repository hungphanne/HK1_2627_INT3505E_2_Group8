"""Unit tests for TV3 performance suite helpers (no live Docker required)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
from zoneinfo import ZoneInfoNotFoundError

import pytest

PERF_DIR = Path(__file__).resolve().parent


def _load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, PERF_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


locustfile = _load_module("locustfile")
run_perf_suite = _load_module("run_perf_suite")
verify_conflict_probe = _load_module("verify_conflict_probe")


class _DummyResponse:
    def __init__(self, status_code: int, payload=None, json_error: bool = False):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error
        self.succeeded = False
        self.failed_reason = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def json(self):
        if self._json_error:
            raise ValueError("invalid json")
        return self._payload

    def success(self):
        self.succeeded = True

    def failure(self, reason: str):
        self.failed_reason = reason


class _DummyClient:
    def __init__(self, post_response: _DummyResponse):
        self._post_response = post_response
        self.patch_calls = 0

    def post(self, *_args, **_kwargs):
        return self._post_response

    def patch(self, *_args, **_kwargs):
        self.patch_calls += 1
        return _DummyResponse(200, {"status": "cancelled"})


def test_verify_timezone_succeeds_and_raises_on_missing_tzdata(monkeypatch):
    tz = locustfile._verify_timezone()
    assert str(tz) == "Asia/Ho_Chi_Minh"

    def _missing(_name: str):
        raise ZoneInfoNotFoundError("missing")

    monkeypatch.setattr(locustfile, "ZoneInfo", _missing)
    with pytest.raises(RuntimeError, match="tzdata"):
        locustfile._verify_timezone()


def test_ensure_catalog_seed_and_auto_multipage(monkeypatch):
    locustfile._CATALOG_BY_KEY.clear()
    monkeypatch.setenv("PERF_CATALOG_MODE", "seed")
    hotels, rooms, cities = locustfile._ensure_catalog("http://127.0.0.1:18088")
    assert len(hotels) == 2
    assert len(rooms) == 8
    assert cities == ("Hà Nội", "Đà Nẵng")

    # Mock a 25-hotel Đà Nẵng dataset across 2 pages (2 active rooms per hotel + 1 inactive skipped)
    hotel_items = [
        {"id": f"10000000-0000-4000-8000-{idx:012d}", "city": "Đà Nẵng"}
        for idx in range(1, 26)
    ]

    def fake_get_json(url: str) -> dict:
        if "/api/v1/hotels?" in url:
            if "page=1&" in url:
                return {"data": hotel_items[:20], "pagination": {"page": 1, "total_pages": 2}}
            return {"data": hotel_items[20:], "pagination": {"page": 2, "total_pages": 2}}
        if "/rooms?" in url:
            hid = url.split("/api/v1/hotels/")[1].split("/rooms")[0]
            suffix = hid[-4:]
            return {
                "data": [
                    {"id": f"20000000-0000-4000-8000-00000001{suffix}", "hotel_id": hid, "capacity": 2, "active": True},
                    {"id": f"20000000-0000-4000-8000-00000002{suffix}", "hotel_id": hid, "capacity": 4, "active": False},
                ],
                "pagination": {"page": 1, "total_pages": 1},
            }
        raise AssertionError(f"Unexpected URL: {url}")

    locustfile._CATALOG_BY_KEY.clear()
    monkeypatch.setenv("PERF_CATALOG_MODE", "auto")
    monkeypatch.setattr(locustfile, "_http_get_json", fake_get_json)
    d_hotels, d_rooms, d_cities = locustfile._ensure_catalog("http://127.0.0.1:18088")
    assert len(d_hotels) == 25
    assert len(d_rooms) == 25
    assert d_cities == ("Đà Nẵng",)


def test_parse_valid_booking_id_and_contract_failure_on_201():
    valid_uuid = "33333333-3333-4333-8333-333333333333"
    assert locustfile._parse_valid_booking_id(_DummyResponse(201, {"id": valid_uuid})) == valid_uuid
    assert locustfile._parse_valid_booking_id(_DummyResponse(201, {"status": "confirmed"})) is None
    assert locustfile._parse_valid_booking_id(_DummyResponse(201, {"id": "not-a-uuid"})) is None
    assert locustfile._parse_valid_booking_id(_DummyResponse(201, ["bad"])) is None
    assert locustfile._parse_valid_booking_id(_DummyResponse(201, json_error=True)) is None

    with locustfile._TRACKER_LOCK:
        locustfile._STATUS_COUNTS.clear()

    bad_post = _DummyResponse(201, {"status": "confirmed"})
    dummy_client = _DummyClient(bad_post)
    user = SimpleNamespace(
        client=dummy_client,
        _rooms=locustfile.SEED_ROOMS,
        _run_tag="testtag1",
        _auth_headers=lambda extra=None: {"Authorization": "Bearer dummy", **(extra or {})},
        _handle_response=lambda *_args, **_kwargs: False,
    )
    locustfile.HotelGenieUser.booking_create_and_cancel(user)
    assert not bad_post.succeeded
    assert bad_post.failed_reason == "HTTP 201 missing valid UUID booking id"
    assert dummy_client.patch_calls == 0
    with locustfile._TRACKER_LOCK:
        assert locustfile._STATUS_COUNTS[("POST /api/v1/bookings", 201, "contract_error", "INVALID_BOOKING_ID")] == 1


def test_parse_exceptions_csv_and_acceptance_gate(tmp_path: Path):
    empty_csv = tmp_path / "smoke_exceptions.csv"
    empty_csv.write_text("Count,Message,Traceback,Nodes\n", encoding="utf-8")
    assert run_perf_suite._parse_exceptions_csv(empty_csv) == (0, [])

    err_csv = tmp_path / "broken_exceptions.csv"
    err_csv.write_text(
        'Count,Message,Traceback,Nodes\n145,"No time zone found with key Asia/Ho_Chi_Minh","tb...",local\n',
        encoding="utf-8",
    )
    count, entries = run_perf_suite._parse_exceptions_csv(err_csv)
    assert count == 145
    assert len(entries) == 1

    tier_with_exceptions = {
        "name": "smoke",
        "aggregated": {"requests": 100, "failures": 0},
        "exceptions_count": 145,
    }
    acc_fail = run_perf_suite._evaluate_acceptance("smoke", [tier_with_exceptions], None)
    assert acc_fail["exceptions_zero"] is False
    assert acc_fail["smoke_zero_failures"] is True
    assert acc_fail["passed"] is False

    tier_clean = {
        "name": "smoke",
        "aggregated": {"requests": 100, "failures": 0},
        "exceptions_count": 0,
    }
    acc_pass = run_perf_suite._evaluate_acceptance("smoke", [tier_clean], None)
    assert acc_pass["passed"] is True


def test_conflict_probe_room_discovery_and_uuid_check(monkeypatch):
    assert verify_conflict_probe._resolve_target_room("http://127.0.0.1:18088", "seed", None) == (
        verify_conflict_probe.SEEDED_ROOM_ID,
        2,
    )

    def fake_get_json(url: str) -> dict:
        if "/api/v1/hotels?" in url:
            return {"data": [{"id": "h-1"}], "pagination": {"page": 1, "total_pages": 1}}
        if "/api/v1/hotels/h-1/rooms?" in url:
            return {
                "data": [
                    {"id": "r-inactive", "capacity": 2, "active": False},
                    {"id": "r-active", "capacity": 3, "active": True},
                ],
                "pagination": {"page": 1, "total_pages": 1},
            }
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(verify_conflict_probe, "_http_get_json", fake_get_json)
    assert verify_conflict_probe._resolve_target_room("http://127.0.0.1:18088", "auto", None) == ("r-active", 3)
    assert verify_conflict_probe._parse_valid_uuid("bad") is None
    assert verify_conflict_probe._parse_valid_uuid("33333333-3333-4333-8333-333333333333") == (
        "33333333-3333-4333-8333-333333333333"
    )
