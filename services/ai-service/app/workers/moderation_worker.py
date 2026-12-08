from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
import socket
import threading
import time
from typing import Callable

from ..moderation_ports import AIProviderError, ModerationGeminiAdapter
from ..services.moderation_service import (
    ModerationEventValidationError,
    moderate_review_event,
    validate_review_submitted_event,
)
from .outbox_relay import (
    AIOutboxRelay,
    InMemoryModerationStore,
    ModerationStore,
    PostgresModerationStore,
)

try:
    from redis.exceptions import ResponseError
except ModuleNotFoundError:  # Allow unit tests on hosts without redis installed.
    class ResponseError(Exception):
        pass

logger = logging.getLogger("ai-service.moderation-worker")

DEFAULT_RETRY_SCHEDULE = (30.0, 60.0, 120.0, 240.0)


def _parse_retry_schedule(raw: str | None) -> tuple[float, ...]:
    if not raw:
        return DEFAULT_RETRY_SCHEDULE
    values = tuple(max(0.0, float(part.strip())) for part in raw.split(",") if part.strip())
    return values or DEFAULT_RETRY_SCHEDULE


@dataclass(frozen=True)
class ModerationWorkerConfig:
    input_stream: str = "hotelgenie:events:review-submitted"
    output_stream: str = "hotelgenie:events:review-moderated"
    dlq_stream: str = "hotelgenie:events:dlq:ai-moderation-v1"
    consumer_group: str = "ai-moderation-v1"
    consumer_name: str = "ai-worker-1"
    max_attempts: int = 5
    retry_schedule_seconds: tuple[float, ...] = DEFAULT_RETRY_SCHEDULE
    block_ms: int = 5000
    batch_size: int = 10
    reclaim_idle_ms: int = 30000

    @classmethod
    def from_env(cls) -> "ModerationWorkerConfig":
        group = os.getenv("AI_MODERATION_GROUP", "ai-moderation-v1")
        return cls(
            input_stream=os.getenv("REVIEW_SUBMITTED_STREAM", "hotelgenie:events:review-submitted"),
            output_stream=os.getenv("REVIEW_MODERATED_STREAM", "hotelgenie:events:review-moderated"),
            dlq_stream=os.getenv("REVIEW_MODERATION_DLQ_STREAM", f"hotelgenie:events:dlq:{group}"),
            consumer_group=group,
            consumer_name=os.getenv("AI_MODERATION_CONSUMER", socket.gethostname()),
            max_attempts=max(1, int(os.getenv("AI_MODERATION_MAX_ATTEMPTS", "5"))),
            retry_schedule_seconds=_parse_retry_schedule(os.getenv("AI_MODERATION_RETRY_SCHEDULE")),
            block_ms=max(100, int(os.getenv("AI_MODERATION_BLOCK_MS", "5000"))),
            batch_size=max(1, int(os.getenv("AI_MODERATION_BATCH_SIZE", "10"))),
            reclaim_idle_ms=max(1000, int(os.getenv("AI_MODERATION_RECLAIM_IDLE_MS", "30000"))),
        )


def _decode_str(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _decode_fields(fields: dict) -> dict:
    normalized = {_decode_str(k): _decode_str(v) for k, v in fields.items()}
    if "event" in normalized:
        return json.loads(normalized["event"])
    if "payload" in normalized and "event_id" in normalized:
        normalized["payload"] = json.loads(normalized["payload"])
        if "event_version" in normalized:
            normalized["event_version"] = int(normalized["event_version"])
        return normalized
    raise ModerationEventValidationError("Redis stream entry must contain an 'event' JSON field")


class ModerationWorker:
    """Redis Streams worker consuming review.submitted and writing durable ai.outbox."""

    def __init__(
        self,
        redis_client,
        gemini_adapter: ModerationGeminiAdapter,
        config: ModerationWorkerConfig | None = None,
        store: ModerationStore | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        relay: AIOutboxRelay | None = None,
    ):
        self.redis = redis_client
        self.gemini_adapter = gemini_adapter
        self.config = config or ModerationWorkerConfig()
        self.store = store or InMemoryModerationStore()
        self.sleep = sleep_fn
        self.relay = relay
        self._attempts_by_entry: dict[tuple[str, str, str], int] = {}
        self._dlq_sent: set[tuple[str, str, str]] = set()

    def ensure_group(self) -> None:
        try:
            self.redis.xgroup_create(
                name=self.config.input_stream,
                groupname=self.config.consumer_group,
                id="0-0",
                mkstream=True,
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def _send_to_dlq(
        self,
        entry_id: str,
        event_id: str | None,
        correlation_id: str | None,
        event_type: str,
        event_version: int | str | None,
        reason_code: str,
        attempts: int,
    ) -> None:
        dlq_key = (self.config.input_stream, self.config.consumer_group, entry_id)
        if dlq_key in self._dlq_sent:
            return

        dlq_record = {
            "stream": self.config.input_stream,
            "group": self.config.consumer_group,
            "entry_id": entry_id,
            "event_id": event_id or "unknown",
            "correlation_id": correlation_id or "unknown",
            "event_type": event_type,
            "event_version": event_version if event_version is not None else "unknown",
            "reason_code": reason_code,
            "attempts": attempts,
            "failed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        self.redis.xadd(self.config.dlq_stream, {"event": json.dumps(dlq_record, ensure_ascii=False)})
        self._dlq_sent.add(dlq_key)

    def _backoff_for_attempt(self, attempt_number: int) -> float:
        idx = min(attempt_number - 1, len(self.config.retry_schedule_seconds) - 1)
        return self.config.retry_schedule_seconds[idx]

    def process_entry(self, entry_id: object, fields: dict) -> str:
        decoded_id = _decode_str(entry_id)
        entry_key = (self.config.input_stream, self.config.consumer_group, decoded_id)
        started = time.monotonic()

        raw_event: object = None
        try:
            raw_event = _decode_fields(fields)
            submitted_event = validate_review_submitted_event(raw_event)
        except (ValueError, TypeError, ModerationEventValidationError) as exc:
            raw_dict = raw_event if isinstance(raw_event, dict) else {}
            logger.warning(
                "moderation_invalid_event entry_id=%s reason=%s",
                decoded_id,
                type(exc).__name__,
            )
            self._send_to_dlq(
                entry_id=decoded_id,
                event_id=str(raw_dict.get("event_id")) if raw_dict.get("event_id") else None,
                correlation_id=str(raw_dict.get("correlation_id")) if raw_dict.get("correlation_id") else None,
                event_type=str(raw_dict.get("event_type") or "review.submitted"),
                event_version=raw_dict.get("event_version"),
                reason_code="INVALID_EVENT_SCHEMA",
                attempts=1,
            )
            self.redis.xack(self.config.input_stream, self.config.consumer_group, entry_id)
            return "dlq"

        event_id = submitted_event["event_id"]
        correlation_id = submitted_event["correlation_id"]
        review_id = submitted_event["payload"]["review_id"]

        last_error: AIProviderError | None = None
        while self._attempts_by_entry.get(entry_key, 0) < self.config.max_attempts:
            attempt = self._attempts_by_entry.get(entry_key, 0) + 1
            self._attempts_by_entry[entry_key] = attempt
            try:
                moderated_event = moderate_review_event(submitted_event, self.gemini_adapter)
                recorded = self.store.record_moderation_if_new(
                    consumer_name=self.config.consumer_group,
                    submitted_event_id=event_id,
                    moderated_event=moderated_event,
                )
                self.redis.xack(self.config.input_stream, self.config.consumer_group, entry_id)
                self._attempts_by_entry.pop(entry_key, None)
                latency_ms = int((time.monotonic() - started) * 1000)
                if not recorded:
                    logger.info(
                        "moderation_duplicate_skipped event_id=%s review_id=%s entry_id=%s correlation_id=%s latency_ms=%s",
                        event_id,
                        review_id,
                        decoded_id,
                        correlation_id,
                        latency_ms,
                    )
                    return "duplicate"
                logger.info(
                    "moderation_outbox_recorded event_id=%s outbox_event_id=%s review_id=%s status=%s attempt=%s correlation_id=%s latency_ms=%s",
                    event_id,
                    moderated_event["event_id"],
                    review_id,
                    moderated_event["payload"]["moderation_status"],
                    attempt,
                    correlation_id,
                    latency_ms,
                )
                return "processed"
            except AIProviderError as exc:
                last_error = exc
                logger.warning(
                    "moderation_attempt_failed attempt=%s/%s event_id=%s review_id=%s entry_id=%s correlation_id=%s error=%s",
                    attempt,
                    self.config.max_attempts,
                    event_id,
                    review_id,
                    decoded_id,
                    correlation_id,
                    type(exc).__name__,
                )
                if attempt < self.config.max_attempts:
                    backoff = self._backoff_for_attempt(attempt)
                    if backoff > 0:
                        self.sleep(backoff)

        attempts_used = self._attempts_by_entry.get(entry_key, self.config.max_attempts)
        self._send_to_dlq(
            entry_id=decoded_id,
            event_id=event_id,
            correlation_id=correlation_id,
            event_type="review.submitted",
            event_version=submitted_event["event_version"],
            reason_code=type(last_error).__name__ if last_error else "AI_PROVIDER_ERROR",
            attempts=attempts_used,
        )
        self.redis.xack(self.config.input_stream, self.config.consumer_group, entry_id)
        self._attempts_by_entry.pop(entry_key, None)
        logger.error(
            "moderation_sent_to_dlq event_id=%s review_id=%s entry_id=%s correlation_id=%s attempts=%s",
            event_id,
            review_id,
            decoded_id,
            correlation_id,
            attempts_used,
        )
        return "dlq"

    def _reclaim_stale_pending(self) -> int:
        if not hasattr(self.redis, "xautoclaim"):
            return 0
        try:
            claimed = self.redis.xautoclaim(
                name=self.config.input_stream,
                groupname=self.config.consumer_group,
                consumername=self.config.consumer_name,
                min_idle_time=self.config.reclaim_idle_ms,
                start_id="0-0",
                count=self.config.batch_size,
            )
        except ResponseError:
            return 0

        entries = claimed[1] if isinstance(claimed, (list, tuple)) and len(claimed) >= 2 else []
        count = 0
        for entry_id, fields in entries:
            if fields:
                self.process_entry(entry_id, fields)
                count += 1
        return count

    def poll_once(self) -> int:
        processed = self._reclaim_stale_pending()
        batches = self.redis.xreadgroup(
            groupname=self.config.consumer_group,
            consumername=self.config.consumer_name,
            streams={self.config.input_stream: ">"},
            count=self.config.batch_size,
            block=self.config.block_ms,
        )
        if batches:
            for _stream_name, entries in batches:
                for entry_id, fields in entries:
                    self.process_entry(entry_id, fields)
                    processed += 1

        if self.relay is not None:
            self.relay.relay_once()
        return processed

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        self.ensure_group()
        logger.info(
            "moderation_worker_started stream=%s group=%s consumer=%s",
            self.config.input_stream,
            self.config.consumer_group,
            self.config.consumer_name,
        )
        while stop_event is None or not stop_event.is_set():
            self.poll_once()
