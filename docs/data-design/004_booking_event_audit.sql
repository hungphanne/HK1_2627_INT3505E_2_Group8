BEGIN;

CREATE TABLE booking.event_audit (
 consumer_group TEXT NOT NULL,
 event_id UUID NOT NULL,
 event_type TEXT NOT NULL CHECK (event_type IN ('booking.created', 'booking.cancelled')),
 correlation_id TEXT NOT NULL,
 processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY (consumer_group, event_id)
);

COMMIT;
