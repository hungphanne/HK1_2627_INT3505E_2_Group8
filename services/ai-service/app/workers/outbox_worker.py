"""Entrypoint for the standalone AI outbox relay process."""
import json
import logging
import os
import signal
from threading import Event

from sqlalchemy.exc import SQLAlchemyError

from shared.config import environment
from shared.database import Database
from shared.outbox_relay import OutboxRelay, RelaySettings
from shared.redis_streams import (
    REVIEW_MODERATED_STREAM,
    RedisConfigurationError,
    create_redis_client,
)

from ..models import MODELS

logger = logging.getLogger(__name__)


class RelayLogFormatter(logging.Formatter):
    def format(self, record):
        entry = {"level": record.levelname, "logger": record.name, "message": record.getMessage()}
        for key in (
            "event_id", "correlation_id", "redis_entry_id", "redis_stream", "redis_operation",
            "redis_error_type", "error_type", "delay_seconds",
        ):
            if key in record.__dict__:
                entry[key] = record.__dict__[key]
        return json.dumps(entry)


def main():
    handler = logging.StreamHandler()
    handler.setFormatter(RelayLogFormatter())
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), handlers=[handler])
    stop = Event()

    def request_stop(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    try:
        settings = RelaySettings.from_env()
        db_url = environment()["DATABASE_URL"]
        client = create_redis_client()
    except (ValueError, RedisConfigurationError):
        logger.error("ai_relay_invalid_configuration")
        return 1

    database = Database(db_url, "ai", {"Outbox": MODELS["Outbox"]})
    try:
        relay = OutboxRelay(
            database.session,
            database.orm["Outbox"],
            client,
            producer="ai-service",
            stream=REVIEW_MODERATED_STREAM,
            settings=settings,
        )
        logger.info("ai_relay_started")
        relay.run(stop)
        logger.info("ai_relay_stopped")
    except SQLAlchemyError as error:
        logger.error("ai_relay_database_startup_failed", extra={"error_type": type(error).__name__})
        return 1
    finally:
        client.close()
        database.engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
