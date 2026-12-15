"""Seed four example stays in the dedicated local Booking?Review project."""
import argparse
import json
from pathlib import Path
import subprocess
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "hotelgenie-phase2-mod-booking-review"
GATEWAY = "http://127.0.0.1:18285"
COMPOSE = ["docker", "compose", "--env-file", "tests/booking-review-demo.env", "-p", PROJECT]
PASSWORD = "HotelGenieDemo2026!"


def post(path, body):
    request = Request(GATEWAY + "/api/v1" + path, json.dumps(body).encode(),
                      {"Content-Type": "application/json"})
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def seed(smoke=False):
    bound = subprocess.check_output([*COMPOSE, "port", "gateway", "8080"], cwd=ROOT, text=True)
    if bound.strip() != GATEWAY.removeprefix("http://"):
        raise SystemExit("Gateway must belong to the dedicated Booking?Review project")
    email = "booking-review-smoke@example.com" if smoke else "booking-review-demo@example.com"
    credentials = {"email": email, "password": PASSWORD}
    try:
        post("/auth/register", {**credentials, "full_name": "Booking Review Demo"})
    except HTTPError as error:
        if error.code != 409:
            raise
    token = post("/auth/token", credentials)["access_token"]
    request = Request(GATEWAY + "/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=10) as response:
        user_id = UUID(json.load(response)["id"])

    # Stable IDs make reruns safe. The smoke account uses separate demo rooms.
    rows = [(1, 4, -3, 0, "confirmed"), (2, 6, 3, 5, "confirmed"),
            (3, 7, -1, 2, "confirmed"), (4, 8, -4, -2, "cancelled")]
    if smoke:
        rows = [(number + 4, room, start, end, status) for (number, _, start, end, status), room
                in zip(rows, [3, 1, 2, 5])]
    values = ",\n".join(
        f"('51000000-0000-4000-8000-{number:012d}'::uuid, "
        f"'20000000-0000-4000-8000-{room:012d}'::uuid, {start}, {end}, '{status}')"
        for number, room, start, end, status in rows
    )
    statement = f"""
        WITH hotel_date AS (SELECT (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date AS today),
        fixture(id, room_id, starts, ends, status) AS (VALUES {values})
        INSERT INTO booking.bookings
            (id, user_id, room_id, check_in, check_out, guests, price_per_night_vnd,
             total_price_vnd, status, cancelled_at)
        SELECT fixture.id, '{user_id}', rooms.id, today + starts, today + ends, 1,
               price_per_night_vnd, (ends - starts) * price_per_night_vnd, status,
               CASE WHEN status = 'cancelled' THEN now() END
        FROM fixture JOIN hotel.rooms ON rooms.id = fixture.room_id CROSS JOIN hotel_date
        ON CONFLICT (id) DO NOTHING;
    """
    subprocess.run([*COMPOSE, "exec", "-T", "postgres", "psql", "-X", "-v", "ON_ERROR_STOP=1",
                    "-U", "postgres", "-d", "hotelgenie"], cwd=ROOT, input=statement, text=True, check=True)
    print(f"Demo account: {email}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-account", action="store_true")
    seed(parser.parse_args().smoke_account)
