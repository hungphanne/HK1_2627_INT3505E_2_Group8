"""Entrypoint for the standalone AI review moderation worker and outbox relay."""
import logging
import os
import signal
import threading

from redis import Redis

from app.adapters.gemini_moderation_fake import FakeModerationGeminiAdapter
from app.adapters.gemini_moderation_live import LiveModerationGeminiAdapter
from app.workers import (
    AIOutboxRelay,
    InMemoryModerationStore,
    ModerationWorker,
    ModerationWorkerConfig,
    PostgresModerationStore,
)
from shared.config import environment
from shared.database import Database


def _build_gemini_adapter():
    provider = os.getenv("AI_PROVIDER", "fake").strip().lower()
    if provider == "fake":
        return FakeModerationGeminiAdapter()
    if provider == "gemini":
        return LiveModerationGeminiAdapter(
            api_key=os.getenv("GEMINI_API_KEY", ""),
            model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash"),
            timeout_seconds=float(os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "10")),
        )
    raise ValueError(f"Unsupported AI_PROVIDER: {provider}")


def _build_store():
    if os.getenv("DB_PASSWORD"):
        env = environment()
        db = Database(
            env["DATABASE_URL"],
            "ai",
            {"Outbox": "outbox", "ProcessedEvent": "processed_events"},
        )
        return PostgresModerationStore(db)
    return InMemoryModerationStore()


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    config = ModerationWorkerConfig.from_env()
    redis_client = Redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"))
    store = _build_store()
    relay = AIOutboxRelay(
        store=store,
        redis_client=redis_client,
        output_stream=config.output_stream,
    )
    worker = ModerationWorker(
        redis_client=redis_client,
        gemini_adapter=_build_gemini_adapter(),
        config=config,
        store=store,
        relay=relay,
    )

    stop_event = threading.Event()

    def _handle_signal(_signum, _frame):
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)
    worker.run_forever(stop_event=stop_event)


if __name__ == "__main__":
    main()
