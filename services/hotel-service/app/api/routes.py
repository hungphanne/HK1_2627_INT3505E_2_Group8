"""Phase 1 routes copied from the public and internal contracts."""

OPERATIONS = (
    ("listHotels", "GET", "/api/v1/hotels", None),
    ("getHotel", "GET", "/api/v1/hotels/<hotel_id>", None),
    ("listHotelRooms", "GET", "/api/v1/hotels/<hotel_id>/rooms", None),
    ("getRoom", "GET", "/api/v1/rooms/<room_id>", None),
    ("getRoomBookingSnapshot", "GET", "/internal/v1/rooms/<room_id>/booking-snapshot", "booking-service"),
)
