"""Phase 1 routes copied from the public and internal contracts."""

OPERATIONS = (
    ("createBooking", "POST", "/api/v1/bookings", "user"),
    ("listMyBookings", "GET", "/api/v1/bookings", "user"),
    ("getMyBooking", "GET", "/api/v1/bookings/<booking_id>", "user"),
    ("cancelMyBooking", "PATCH", "/api/v1/bookings/<booking_id>", "user"),
    ("checkRoomAvailability", "POST", "/internal/v1/availability/check", "hotel-service"),
)
