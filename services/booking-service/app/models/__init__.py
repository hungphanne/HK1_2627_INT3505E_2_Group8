"""ORM class names and tables owned by the booking service."""

MODELS = {
    "Booking": "bookings",
    "IdempotencyKey": "idempotency_keys",
    "Outbox": "outbox",
}
