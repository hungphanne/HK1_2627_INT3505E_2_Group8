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
from uuid import uuid4
from zoneinfo import ZoneInfo

SEEDED_ROOM_ID = "20000000-0000-4000-8000-000000000001"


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
    parser.add_argument("--json-out", type=Path)
    args = parser.parse_args()

    base = args.host.rstrip("/")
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

    today = datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date()
    check_in = (today + timedelta(days=args.day_offset)).isoformat()
    check_out = (today + timedelta(days=args.day_offset + 1)).isoformat()
    barrier = Barrier(args.threads)

    def attempt(idx: int) -> dict:
        barrier.wait(timeout=10)
        status, body = _http_json(
            "POST",
            f"{base}/api/v1/bookings",
            {
                "room_id": SEEDED_ROOM_ID,
                "check_in": check_in,
                "check_out": check_out,
                "guests": 2,
            },
            headers={
                "Authorization": f"Bearer {token}",
                "Idempotency-Key": f"probe-{tag}-{idx:02d}",
            },
        )
        return {
            "status": status,
            "code": body.get("code", "") if status >= 400 else "CREATED",
            "booking_id": body.get("id") if status == 201 else None,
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
        "room_id": SEEDED_ROOM_ID,
        "check_in": check_in,
        "check_out": check_out,
        "outcomes": [
            {"status": status, "code": code, "count": count}
            for (status, code), count in sorted(counts.items())
        ],
        "created_count": len(created_ids),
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
        and summary["business_conflict_409_count"] == args.threads - 1
        and summary["system_error_count"] == 0
        and cleanup_statuses == [200]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
