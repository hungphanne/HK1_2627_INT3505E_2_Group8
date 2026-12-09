"""Entrypoint for the AI moderation consumer and outbox relay."""
import argparse
import json
import logging
from math import isfinite
import os
import signal
from threading import Event

from app.adapters.gemini_moderation_fake import FakeModerationGeminiAdapter
from app.adapters.gemini_moderation_live import LiveModerationGeminiAdapter
from app.models import MODELS
from app.workers.moderation_worker import ModerationHandler
from shared.config import environment
from shared.database import Database
from shared.outbox_relay import OutboxRelay, RelaySettings
from shared.redis_streams import (
    REVIEW_MODERATED_STREAM, REVIEW_SUBMITTED_STREAM, STREAM_GROUPS, RedisSettings, create_redis_client,
)
from shared.stream_consumer import ConsumerSettings
from shared.stream_reliability import ReliabilitySettings, ReliableStreamConsumer
from shared.stream_retry_store import StreamRetryStore


class WorkerLogFormatter(logging.Formatter):
    def format(self, record):
        fields = {
            "level": record.levelname, "logger": record.name, "message": record.getMessage(),
        }
        for key in (
            "consumer_group", "consumer_name", "event_id", "event_type", "redis_entry_id",
            "redis_stream", "outcome", "error_type", "correlation_id", "attempt", "reason_code",
            "processing_ms", "dlq_entry_id",
        ):
            if key in record.__dict__:
                fields[key] = record.__dict__[key]
        return json.dumps(fields)


def build_adapter(policy):
    provider = os.getenv("AI_PROVIDER", "fake").strip().lower()
    if provider == "fake":
        return FakeModerationGeminiAdapter()
    if provider == "gemini":
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        timeout = float(os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "6"))
        if not api_key or not isfinite(timeout) or not 0 < timeout * 1000 < policy.handler_timeout_ms:
            raise ValueError("Gemini key and a timeout below the handler budget are required")
        return LiveModerationGeminiAdapter(
            api_key=api_key, model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash"), timeout_seconds=timeout,
        )
    raise ValueError("Unsupported AI_PROVIDER")


def build_consumer(db, client, settings, adapter, policy):
    stream = REVIEW_SUBMITTED_STREAM
    group = STREAM_GROUPS[stream]
    handler = ModerationHandler(db, adapter, group, policy.handler_timeout_ms)
    return ReliableStreamConsumer(
        client, stream=stream, handlers={"review.submitted": handler},
        settings=ConsumerSettings.from_env(settings.socket_timeout), policy=policy,
        store=StreamRetryStore(db.session, db.orm["StreamRetry"].__table__, stream, group),
        processed_check=handler.was_processed,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("consume", "relay"))
    args = parser.parse_args()
    handler = logging.StreamHandler()
    handler.setFormatter(WorkerLogFormatter())
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), handlers=[handler])
    if os.getenv("DB_USER") != "hg_ai" or not os.getenv("DB_PASSWORD"):
        parser.error("AI worker requires PostgreSQL credentials for hg_ai")
    db = Database(environment()["DATABASE_URL"], "ai", MODELS)
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())

    try:
        db.ping()
        settings = RedisSettings.from_env()
        with create_redis_client(settings, decode_responses=False) as client:
            if args.mode == "relay":
                OutboxRelay(
                    db.session, db.orm["Outbox"], client, producer="ai-service",
                    stream=REVIEW_MODERATED_STREAM, settings=RelaySettings.from_env(),
                ).run(stop)
            else:
                policy = ReliabilitySettings.from_env(settings)
                build_consumer(db, client, settings, build_adapter(policy), policy).run(stop)
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main()
