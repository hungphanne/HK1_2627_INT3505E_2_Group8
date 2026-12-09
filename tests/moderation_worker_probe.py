"""Run one fault-injected AI consumer step inside the real AI service image."""
from dataclasses import replace
import json
import sys

from redis.exceptions import ConnectionError

from app.adapters.gemini_moderation_fake import FakeModerationGeminiAdapter
from shared.config import environment
from shared.database import Database
from shared.redis_streams import REVIEW_SUBMITTED_STREAM, RedisSettings, create_redis_client, initialize_consumer_groups
from shared.stream_reliability import ReliabilitySettings
from worker import build_consumer


class CountingAdapter(FakeModerationGeminiAdapter):
    calls = 0

    def moderate_review(self, content, rating):
        self.calls += 1
        return super().moderate_review(content, rating)


def fail_ack(*args, **kwargs):
    raise ConnectionError("Test fault before XACK")


def main(mode, entry_id=None):
    db = Database(environment()["DATABASE_URL"], "ai", {
        "Outbox": "outbox", "ProcessedEvent": "processed_events", "StreamRetry": "stream_retry",
    })
    settings = RedisSettings.from_env()
    adapter = CountingAdapter("timeout" if mode == "retry" else None)
    policy = replace(ReliabilitySettings.from_env(settings), retry_delays=(1, 1, 1, 1))

    try:
        with create_redis_client(settings, decode_responses=False) as client:
            initialize_consumer_groups(client, stream=REVIEW_SUBMITTED_STREAM)
            worker = build_consumer(db, client, settings, adapter, policy)
            if mode == "lose_ack":
                client.xack = fail_ack
            if mode == "recover" and entry_id:
                # Age the pending delivery deterministically so production XAUTOCLAIM picks it up.
                client.xclaim(worker.stream, worker.group, worker.consumer_name, 0, [entry_id],
                              idle=policy.reclaim_idle_ms + 1, justid=True)
                count = worker.recover_once()
            elif mode == "recover":
                count = worker.recover_once()
            else:
                count = worker.consume_once()
            print(json.dumps({"provider_calls": adapter.calls, "acks": count}))
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main(*sys.argv[1:])
