-- Preserve the original 201 body for replay even if the referenced booking later changes.
BEGIN;
ALTER TABLE booking.idempotency_keys ADD COLUMN response_body JSONB;

-- Upgrade existing successful reservations using immutable creation fields.
UPDATE booking.idempotency_keys AS idem
SET response_body = jsonb_build_object(
    'id', b.id, 'user_id', b.user_id, 'room_id', b.room_id, 'check_in', b.check_in,
    'check_out', b.check_out, 'guests', b.guests, 'total_price_vnd', b.total_price_vnd,
    'status', 'confirmed', 'created_at', b.created_at)
FROM booking.bookings AS b
WHERE idem.booking_id = b.id AND idem.response_status = 201;

ALTER TABLE booking.idempotency_keys ADD CONSTRAINT idem_creation_body
CHECK (response_status IS DISTINCT FROM 201 OR
       (booking_id IS NOT NULL AND response_body IS NOT NULL AND jsonb_typeof(response_body) = 'object'));
COMMIT;
