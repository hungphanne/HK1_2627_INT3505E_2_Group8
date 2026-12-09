"""Run one fault-injected AI consumer step inside the real AI service image."""
from dataclasses import replace
import json
import sys

from redis.exceptions import ConnectionError

from app.adapters.gemini_moderation_fake import FakeModerationGeminiAdapter
from app.models import MODELS
from shared.config import environment
from shared.database import Database
from shared.outbox_relay import OutboxRelay, RelaySettings
from shared.redis_streams import (
    REVIEW_MODERATED_STREAM, REVIEW_SUBMITTED_STREAM, RedisSettings, RedisUnavailableError,
    create_redis_client, initialize_consumer_groups,
)
from shared.stream_reliability import ReliabilitySettings
from worker import build_consumer


class CountingAdapter(FakeModerationGeminiAdapter):
    calls = 0

    def moderate_review(self, content, rating):
        self.calls += 1
        return super().moderate_review(content, rating)


def redis_drop(*args, **kwargs):
    raise ConnectionError("Test Redis network fault")


def relay_once(db, client, fail):
    relay = OutboxRelay(
        db.session, db.orm["Outbox"], client, producer="ai-service",
        stream=REVIEW_MODERATED_STREAM, settings=RelaySettings(),
    )
    if fail:
        client.xadd = redis_drop
        try:
            relay.poll_once()
        except RedisUnavailableError:
            return {"redis_unavailable": True}
        raise AssertionError("Expected relay to report the Redis failure")
    return {"scanned": relay.poll_once()}


def main(mode, entry_id=None):
    db = Database(environment()["DATABASE_URL"], "ai", MODELS)
    settings = RedisSettings.from_env()
    terminal = mode in ("terminal_retry", "terminal_recover")
    adapter = CountingAdapter("timeout" if terminal or mode == "retry" else None)
    policy = replace(ReliabilitySettings.from_env(settings),
                     max_attempts=2 if terminal else 5, retry_delays=(1, 1, 1, 1))

    try:
        with create_redis_client(settings, decode_responses=False) as client:
            if mode in ("relay_drop", "relay_recover"):
                print(json.dumps(relay_once(db, client, fail=mode == "relay_drop")))
                return
            initialize_consumer_groups(client, stream=REVIEW_SUBMITTED_STREAM)
            worker = build_consumer(db, client, settings, adapter, policy)
            if mode == "lose_ack":
                client.xack = redis_drop
            if mode == "recover" and entry_id:
                # Age the pending delivery deterministically so production XAUTOCLAIM picks it up.
                client.xclaim(worker.stream, worker.group, worker.consumer_name, 0, [entry_id],
                              idle=policy.reclaim_idle_ms + 1, justid=True)
                count = worker.recover_once()
            elif mode in ("recover", "terminal_recover"):
                count = worker.recover_once()
            else:
                count = worker.consume_once()
            print(json.dumps({"provider_calls": adapter.calls, "acks": count}))
    finally:
        db.engine.dispose()


if __name__ == "__main__":
    main(*sys.argv[1:])
