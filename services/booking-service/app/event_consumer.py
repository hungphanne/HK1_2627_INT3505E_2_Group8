"""Standalone Booking event audit worker."""
import json
import logging
import signal
from threading import Event

from sqlalchemy.exc import SQLAlchemyError

from shared.config import environment
from shared.database import Database
from shared.redis_streams import BOOKING_STREAM, STREAM_GROUPS, RedisSettings, create_redis_client
from shared.stream_consumer import ConsumerSettings
from shared.stream_reliability import ReliabilitySettings, ReliableStreamConsumer
from shared.stream_retry_store import StreamRetryStore

from .event_audit import BookingEventAudit


logger = logging.getLogger(__name__)


class ConsumerLogFormatter(logging.Formatter):
    def format(self, record):
        data = {"level": record.levelname, "logger": record.name, "message": record.getMessage()}
        for key in (
            "consumer_group", "consumer_name", "event_id", "event_type", "redis_entry_id", "redis_stream",
            "outcome", "reason", "error_type", "redis_operation", "redis_error_type", "correlation_id",
            "attempt", "reason_code", "processing_ms", "dlq_entry_id",
        ):
            if key in record.__dict__:
                data[key] = record.__dict__[key]
        return json.dumps(data)


def main():
    handler = logging.StreamHandler()
    handler.setFormatter(ConsumerLogFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    stop = Event()

    def request_stop(signum, frame):
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    try:
        redis_settings = RedisSettings.from_env()
        settings = ConsumerSettings.from_env(redis_settings.socket_timeout)
        policy = ReliabilitySettings.from_env(redis_settings)
        db_url = environment()["DATABASE_URL"]
    except ValueError:
        logger.error("booking_consumer_invalid_configuration")
        return 1

    database = Database(db_url, "booking", {"EventAudit": "event_audit", "StreamRetry": "stream_retry"})
    try:
        with create_redis_client(redis_settings, decode_responses=False) as client:
            group = STREAM_GROUPS[BOOKING_STREAM]
            audit = BookingEventAudit(database.session, database.orm["EventAudit"], group, policy.handler_timeout_ms)
            store = StreamRetryStore(database.session, database.orm["StreamRetry"].__table__, BOOKING_STREAM, group)
            consumer = ReliableStreamConsumer(
                client, stream=BOOKING_STREAM, handlers={"booking.created": audit, "booking.cancelled": audit},
                settings=settings, store=store, policy=policy, processed_check=audit.was_processed,
            )
            logger.info("booking_consumer_started", extra=consumer.log_context)
            consumer.run(stop)
            logger.info("booking_consumer_stopped", extra=consumer.log_context)
    except SQLAlchemyError as error:
        logger.error("booking_consumer_database_startup_failed", extra={"error_type": type(error).__name__})
        return 1
    finally:
        database.engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
