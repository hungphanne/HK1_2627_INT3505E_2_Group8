BEGIN;

CREATE TABLE booking.stream_retry (
 stream TEXT NOT NULL,
 consumer_group TEXT NOT NULL,
 entry_id TEXT NOT NULL,
 attempt_count INTEGER NOT NULL CHECK (attempt_count >= 0),
 state TEXT NOT NULL CHECK (state IN ('running', 'retry', 'ack', 'dead', 'orphaned')),
 reason_code TEXT,
 first_failed_at TIMESTAMPTZ,
 last_failed_at TIMESTAMPTZ,
 next_retry_at TIMESTAMPTZ,
 dlq_metadata JSONB,
 PRIMARY KEY (stream, consumer_group, entry_id)
);

CREATE INDEX ix_booking_stream_retry_due
 ON booking.stream_retry (stream, consumer_group, next_retry_at, entry_id)
 WHERE state = 'retry';

COMMIT;
