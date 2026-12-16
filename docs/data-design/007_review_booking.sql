-- Keep pre-migration reviews without a guessed booking association.
BEGIN;
ALTER TABLE review.reviews ADD COLUMN booking_id uuid,
    ADD CONSTRAINT reviews_booking_id_unique UNIQUE (booking_id);
CREATE INDEX reviews_owner_history_idx ON review.reviews (user_id, created_at DESC, id DESC);
COMMIT;
