"""Controlled concurrency probe verifying expected 409 BOOKING_OVERLAP vs 5xx system errors."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from pathlib import Path
from threading import Barrier
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SEEDED_ROOM_ID = "20000000-0000-4000-8000-000000000001"
SEEDED_ROOM_CAPACITY = 2


def _verify_timezone() -> ZoneInfo:
    try:
        return ZoneInfo("Asia/Ho_Chi_Minh")
    except ZoneInfoNotFoundError as err:
        raise RuntimeError(
            "Timezone 'Asia/Ho_Chi_Minh' is unavailable (missing tzdata). "
            "Install dependencies with: pip install -r tests/performance/requirements.txt"
        ) from err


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


def _resolve_target_room(base: str, catalog_mode: str, explicit_room_id: str | None) -> tuple[str, int]:
    if explicit_room_id:
        room = _http_get_json(f"{base}/api/v1/rooms/{explicit_room_id}")
        return str(room["id"]), max(1, int(room.get("capacity") or 1))
    if catalog_mode == "seed":
        return SEEDED_ROOM_ID, SEEDED_ROOM_CAPACITY

    page = 1
    while True:
        hotels_payload = _http_get_json(f"{base}/api/v1/hotels?page={page}&per_page=100")
        hotels = hotels_payload.get("data") or []
        for hotel in hotels:
            r_page = 1
            while True:
                rooms_payload = _http_get_json(f"{base}/api/v1/hotels/{hotel['id']}/rooms?page={r_page}&per_page=100")
                rooms = rooms_payload.get("data") or []
                for room in rooms:
                    if room.get("active", True) and int(room.get("capacity") or 0) >= 1:
                        return str(room["id"]), int(room["capacity"])
                r_total_pages = int((rooms_payload.get("pagination") or {}).get("total_pages") or 1)
                if r_page >= r_total_pages or not rooms:
                    break
                r_page += 1
        total_pages = int((hotels_payload.get("pagination") or {}).get("total_pages") or 1)
        if page >= total_pages or not hotels:
            break
        page += 1
    raise RuntimeError(f"No active room found via {base}/api/v1/hotels")


def _parse_valid_uuid(raw_id: object) -> str | None:
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None
    try:
        return str(UUID(raw_id))
    except (ValueError, AttributeError):
        return None


def _http_json(method: str, url: str, payload: dict, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = Request(url, data=json.dumps(payload).encode("utf-8"), method=method, headers=req_headers)
    try:
        with urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"detail": raw}
        return err.code, body
    except URLError as err:
        return 0, {"code": "CONNECTION_ERROR", "detail": str(err)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify booking overlap business conflicts vs system errors.")
    parser.add_argument("--host", default="http://127.0.0.1:18088")
    parser.add_argument("--threads", type=int, default=10)
    parser.add_argument("--day-offset", type=int, default=2500)
    parser.add_argument("--catalog-mode", choices=("auto", "seed"), default="auto")
    parser.add_argument("--room-id", default=None)
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()

    tz = _verify_timezone()
    base = args.host.rstrip("/")
    room_id, room_capacity = _resolve_target_room(base, args.catalog_mode, args.room_id)
    guests = min(room_capacity, 2)

    tag = uuid4().hex[:10]
    email = f"probe-{tag}@example.com"
    password = f"ProbePass!{tag}"

    reg_status, reg_body = _http_json(
        "POST",
        f"{base}/api/v1/auth/register",
        {"email": email, "password": password, "full_name": "Conflict Probe"},
    )
    if reg_status != 201:
        raise RuntimeError(f"Register failed ({reg_status}): {reg_body.get('code')}")

    tok_status, tok_body = _http_json(
        "POST",
        f"{base}/api/v1/auth/token",
        {"email": email, "password": password},
    )
    if tok_status != 200 or "access_token" not in tok_body:
        raise RuntimeError(f"Token failed ({tok_status}): {tok_body.get('code')}")
    token = tok_body["access_token"]

    today = datetime.now(tz).date()
    check_in = (today + timedelta(days=args.day_offset)).isoformat()
    check_out = (today + timedelta(days=args.day_offset + 1)).isoformat()
    barrier = Barrier(args.threads)

    def attempt(idx: int) -> dict:
        barrier.wait(timeout=10)
        status, body = _http_json(
            "POST",
            f"{base}/api/v1/bookings",
            {
                "room_id": room_id,
                "check_in": check_in,
                "check_out": check_out,
                "guests": guests,
            },
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": f"probe-{tag}-{idx:02d}",
            },
        )
        valid_id = _parse_valid_uuid(body.get("id")) if status == 201 and isinstance(body, dict) else None
        if status == 201 and valid_id is None:
            code = "INVALID_BOOKING_ID"
        elif status >= 400 and isinstance(body, dict):
            code = str(body.get("code", ""))
        else:
            code = "CREATED"
        return {
            "status": status,
            "code": code,
            "booking_id": valid_id,
            "contract_error": status == 201 and valid_id is None,
        }

    with ThreadPoolExecutor(max_workers=args.threads) as pool:
        results = list(pool.map(attempt, range(args.threads)))

    created_ids = [r["booking_id"] for r in results if r["booking_id"]]
    cleanup_statuses = []
    for booking_id in created_ids:
        c_status, _ = _http_json(
            "PATCH",
            f"{base}/api/v1/bookings/{booking_id}",
            {"status": "cancelled"},
            headers={"Authorization": f"Bearer {token}"},
        )
        cleanup_statuses.append(c_status)

    counts = Counter((r["status"], r["code"]) for r in results)
    summary = {
        "threads": args.threads,
        "catalog_mode": args.catalog_mode,
        "room_id": room_id,
        "check_in": check_in,
        "check_out": check_out,
        "outcomes": [
            {"status": status, "code": code, "count": count}
            for (status, code), count in sorted(counts.items())
        ],
        "created_count": len(created_ids),
        "contract_error_count": sum(1 for r in results if r["contract_error"]),
        "cleanup_cancelled_statuses": cleanup_statuses,
        "business_conflict_409_count": sum(1 for r in results if r["status"] == 409 and r["code"] == "BOOKING_OVERLAP"),
        "system_error_count": sum(1 for r in results if r["status"] == 0 or r["status"] >= 500),
    }

    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    ok = (
        summary["created_count"] == 1
        and summary["contract_error_count"] == 0
        and summary["business_conflict_409_count"] == args.threads - 1
        and summary["system_error_count"] == 0
        and cleanup_statuses == [200]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
