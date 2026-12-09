"""Entrypoint for the Review outbox relay and moderation consumer."""
import argparse
import logging
import os
import signal
from threading import Event
from uuid import UUID

from app.events import apply_moderation
from shared.config import environment
from shared.database import Database
from shared.outbox_relay import OutboxRelay, RelaySettings
from shared.redis_streams import (
    REVIEW_MODERATED_STREAM, REVIEW_SUBMITTED_STREAM, STREAM_GROUPS, RedisSettings, create_redis_client,
)
from shared.stream_consumer import ConsumerSettings
from shared.stream_reliability import ReliabilitySettings, ReliableStreamConsumer, TransientEventError
from shared.stream_retry_store import StreamRetryStore


def build_consumer(db, client, settings):
    stream = REVIEW_MODERATED_STREAM
    group = STREAM_GROUPS[stream]
    policy = ReliabilitySettings.from_env(settings)

    def handle(event):
        try:
            outcome = apply_moderation(db, event, timeout_ms=policy.handler_timeout_ms)
        except ValueError as error:
            raise TransientEventError("Submitted review is unavailable") from error
        return "processed" if outcome in ("applied", "stale") else outcome

    def was_processed(event):
        with db.session() as session:
            return session.get(db.orm["ProcessedEvent"], (group, UUID(event["event_id"]))) is not None

    return ReliableStreamConsumer(
        client, stream=stream, handlers={"review.moderated": handle},
        settings=ConsumerSettings.from_env(settings.socket_timeout), policy=policy,
        store=StreamRetryStore(db.session, db.orm["StreamRetry"].__table__, stream, group),
        processed_check=was_processed,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("consume", "relay"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if os.getenv("DB_USER") != "hg_review" or not os.getenv("DB_PASSWORD"):
        parser.error("Review worker requires PostgreSQL credentials for hg_review")
    db = Database(environment()["DATABASE_URL"], "review", {
        "Review": "reviews", "Outbox": "outbox", "ProcessedEvent": "processed_events", "StreamRetry": "stream_retry",
    })
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())

    try:
        db.ping()
        settings = RedisSettings.from_env()
        with create_redis_client(settings, decode_responses=False) as client:
            if args.mode == "relay":
                OutboxRelay(
                    db.session, db.orm["Outbox"], client, producer="review-service",
                    stream=REVIEW_SUBMITTED_STREAM, settings=RelaySettings.from_env(),
                ).run(stop)
            else:
                build_consumer(db, client, settings).run(stop)
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
