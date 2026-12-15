"""TV4 Week 15 API Lifecycle Demo: v1 (page-based) -> v2 (cursor-based) Pagination.

Reproducibly demonstrates:
  1. How v1 offset pagination (/api/v1/bookings?page=N&per_page=K) produces
     duplicate records when a new booking is inserted between page fetches.
  2. How proposed v2 cursor pagination (/api/v2/bookings?limit=K&cursor=...)
     stays stable with zero duplicates under concurrent inserts.
  3. Consumer impact: a legacy v1 consumer breaks against v2's breaking schema
     changes (data -> items, pagination -> page_info, per_page -> limit), while
     dual-version support with Deprecation/Sunset headers lets consumers migrate safely.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json


@dataclass(frozen=True)
class BookingRecord:
    id: str
    created_at: str
    room_id: str
    status: str = "confirmed"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "room_id": self.room_id,
            "status": self.status,
        }


def encode_cursor(created_at: str, booking_id: str) -> str:
    payload = json.dumps({"created_at": created_at, "id": booking_id}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[str, str]:
    padded = cursor + "=" * (-len(cursor) % 4)
    obj = json.loads(base64.urlsafe_b64decode(padded).decode())
    return obj["created_at"], obj["id"]


class SimulatedBookingAPI:
    """In-memory simulation matching services/booking-service ordering (created_at DESC, id DESC)."""

    def __init__(self):
        base = datetime(2026, 12, 15, 10, 0, 0, tzinfo=timezone.utc)
        self.rows: list[BookingRecord] = [
            BookingRecord(
                id=f"30000000-0000-4000-8000-00000000000{i}",
                created_at=(base + timedelta(minutes=i)).isoformat(),
                room_id="20000000-0000-4000-8000-000000000002",
            )
            for i in range(1, 5)
        ]

    def insert_new_booking(self):
        newest = BookingRecord(
            id="30000000-0000-4000-8000-000000000099",
            created_at=datetime(2026, 12, 15, 10, 30, 0, tzinfo=timezone.utc).isoformat(),
            room_id="20000000-0000-4000-8000-000000000002",
        )
        self.rows.append(newest)
        return newest

    def _ordered(self) -> list[BookingRecord]:
        return sorted(self.rows, key=lambda r: (r.created_at, r.id), reverse=True)

    def get_v1_bookings(self, page: int = 1, per_page: int = 2) -> tuple[dict, dict]:
        ordered = self._ordered()
        total = len(ordered)
        offset = (page - 1) * per_page
        slice_rows = ordered[offset:offset + per_page]
        headers = {
            "Deprecation": "true",
            "Sunset": "Wed, 30 Jun 2027 23:59:59 GMT",
            "Link": '</api/v2/bookings>; rel="successor-version"',
        }
        body = {
            "data": [r.to_dict() for r in slice_rows],
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total": total,
                "total_pages": (total + per_page - 1) // per_page,
            },
        }
        return headers, body

    def get_v2_bookings(self, limit: int = 2, cursor: str | None = None) -> tuple[dict, dict]:
        ordered = self._ordered()
        if cursor is not None:
            c_time, c_id = decode_cursor(cursor)
            ordered = [r for r in ordered if (r.created_at, r.id) < (c_time, c_id)]
        page_rows = ordered[:limit]
        has_more = len(ordered) > limit
        next_cursor = encode_cursor(page_rows[-1].created_at, page_rows[-1].id) if has_more and page_rows else None
        headers = {"API-Version": "2"}
        body = {
            "items": [r.to_dict() for r in page_rows],
            "page_info": {
                "limit": limit,
                "next_cursor": next_cursor,
                "has_more": has_more,
            },
        }
        return headers, body


def legacy_v1_consumer_parse(response_body: dict) -> list[str]:
    """Represents an existing v1 client expecting `data` and `pagination.total_pages`."""
    _ = response_body["pagination"]["total_pages"]
    return [item["id"] for item in response_body["data"]]


def migrated_v2_consumer_parse(response_body: dict) -> tuple[list[str], str | None]:
    """Represents a migrated v2 client expecting `items` and `page_info.next_cursor`."""
    return [item["id"] for item in response_body["items"]], response_body["page_info"]["next_cursor"]


def main():
    print("=== HotelGenie W15 API Lifecycle Demo: v1 -> v2 Pagination ===")

    # 1. v1 offset pagination under concurrent insert
    api_v1 = SimulatedBookingAPI()
    hdrs1, v1_p1 = api_v1.get_v1_bookings(page=1, per_page=2)
    ids_v1_p1 = legacy_v1_consumer_parse(v1_p1)
    inserted = api_v1.insert_new_booking()
    _, v1_p2 = api_v1.get_v1_bookings(page=2, per_page=2)
    ids_v1_p2 = legacy_v1_consumer_parse(v1_p2)
    v1_dupes = set(ids_v1_p1) & set(ids_v1_p2)
    print(f"[1] v1 page=1 IDs: {ids_v1_p1}")
    print(f"    Deprecation headers during parallel support: {hdrs1}")
    print(f"    (Concurrent insert of booking {inserted.id})")
    print(f"[2] v1 page=2 IDs: {ids_v1_p2} -> DUPLICATE DETECTED: {sorted(v1_dupes)}")

    # 2. v2 cursor pagination under identical concurrent insert
    api_v2 = SimulatedBookingAPI()
    _, v2_p1 = api_v2.get_v2_bookings(limit=2)
    ids_v2_p1, next_cursor = migrated_v2_consumer_parse(v2_p1)
    api_v2.insert_new_booking()
    _, v2_p2 = api_v2.get_v2_bookings(limit=2, cursor=next_cursor)
    ids_v2_p2, _ = migrated_v2_consumer_parse(v2_p2)
    v2_dupes = set(ids_v2_p1) & set(ids_v2_p2)
    print(f"[3] v2 page 1 IDs: {ids_v2_p1} (next_cursor={next_cursor[:24]}...)")
    print(f"    (Concurrent insert of booking {inserted.id})")
    print(f"[4] v2 page 2 IDs: {ids_v2_p2} -> DUPLICATES: {sorted(v2_dupes)} (stable keyset!)")

    # 3. Legacy v1 consumer calling v2 endpoint directly (breaking change demonstration)
    try:
        legacy_v1_consumer_parse(v2_p1)
        broken = False
    except KeyError as exc:
        broken = True
        print(f"[5] Legacy v1 consumer calling /api/v2/bookings -> BREAKS with KeyError({exc})!")

    assert len(v1_dupes) == 1, "Expected duplicate in v1 offset pagination"
    assert len(v2_dupes) == 0, "Expected zero duplicates in v2 cursor pagination"
    assert broken, "Expected legacy v1 consumer to break on v2 breaking schema"
    print("Result: PASS (v1 drift reproduced, v2 stability verified, breaking consumer impact demonstrated)")


if __name__ == "__main__":
    main()
