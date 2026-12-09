"""Standalone AI review moderation consumer using WP1 ReliableStreamConsumer."""
import json
import logging
import os
import signal
from threading import Event

from sqlalchemy.exc import SQLAlchemyError

from shared.config import environment
from shared.database import Database
from shared.redis_streams import (
    REVIEW_SUBMITTED_STREAM,
    STREAM_GROUPS,
    RedisConfigurationError,
    RedisSettings,
    create_redis_client,
)
from shared.stream_consumer import ConsumerSettings
from shared.stream_reliability import ReliabilitySettings, ReliableStreamConsumer
from shared.stream_retry_store import StreamRetryStore

from ..adapters.gemini_moderation_fake import FakeModerationGeminiAdapter
from ..adapters.gemini_moderation_live import LiveModerationGeminiAdapter
from ..models import MODELS
from .moderation_handler import ReviewModerationHandler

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


def _build_gemini_adapter(handler_timeout_ms: int):
    provider = os.getenv("AI_PROVIDER", "fake").strip().lower()
    if provider == "fake":
        return FakeModerationGeminiAdapter()
    if provider == "gemini":
        default_timeout = max(1.0, handler_timeout_ms / 1000.0)
        timeout = float(os.getenv("AI_REQUEST_TIMEOUT_SECONDS", str(default_timeout)))
        return LiveModerationGeminiAdapter(
            api_key=os.getenv("GEMINI_API_KEY", ""),
            model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash"),
            timeout_seconds=timeout,
        )
    raise ValueError(f"Unsupported AI_PROVIDER: {provider}")


def main():
    handler = logging.StreamHandler()
    handler.setFormatter(ConsumerLogFormatter())
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), handlers=[handler])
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
        gemini_adapter = _build_gemini_adapter(policy.handler_timeout_ms)
    except (ValueError, RedisConfigurationError):
        logger.error("ai_moderation_consumer_invalid_configuration")
        return 1

    database = Database(db_url, "ai", MODELS)
    try:
        with create_redis_client(redis_settings, decode_responses=False) as client:
            group = STREAM_GROUPS[REVIEW_SUBMITTED_STREAM]
            moderation_handler = ReviewModerationHandler(
                session_factory=database.session,
                processed_model=database.orm["ProcessedEvent"],
                outbox_model=database.orm["Outbox"],
                group=group,
                gemini_adapter=gemini_adapter,
            )
            store = StreamRetryStore(
                database.session,
                database.orm["StreamRetry"].__table__,
                REVIEW_SUBMITTED_STREAM,
                group,
            )
            consumer = ReliableStreamConsumer(
                client,
                stream=REVIEW_SUBMITTED_STREAM,
                handlers={"review.submitted": moderation_handler},
                settings=settings,
                store=store,
                policy=policy,
                processed_check=moderation_handler.was_processed,
            )
            logger.info("ai_moderation_consumer_started", extra=consumer.log_context)
            consumer.run(stop)
            logger.info("ai_moderation_consumer_stopped", extra=consumer.log_context)
    except SQLAlchemyError as error:
        logger.error(
            "ai_moderation_consumer_database_startup_failed",
            extra={"error_type": type(error).__name__},
        )
        return 1
    finally:
        database.engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
