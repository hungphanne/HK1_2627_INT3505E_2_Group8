"""Durable retry, pending recovery and dead-letter delivery for StreamConsumer."""
from dataclasses import dataclass
import json
import logging
from math import isfinite
import os
from time import monotonic
from uuid import UUID

from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from .redis_streams import EVENT_FIELD, EVENT_STREAMS, InvalidEventError, deserialize_event, dlq_stream
from .stream_consumer import StreamConsumer


logger = logging.getLogger(__name__)
DLQ_SCRIPT = """
local existing = redis.call('HGET', KEYS[2], ARGV[1])
if existing then return existing end
local entry = redis.call('XADD', KEYS[1], '*', 'metadata', ARGV[2])
redis.call('HSET', KEYS[2], ARGV[1], entry)
return entry
"""


class TransientEventError(RuntimeError):
    """Handler failure eligible for retry."""


class PermanentEventError(RuntimeError):
    """Handler failure eligible for immediate dead lettering."""


@dataclass(frozen=True)
class ReliabilitySettings:
    max_attempts: int = 5
    reclaim_idle_ms: int = 30000
    retry_delays: tuple = (30, 60, 120, 240)
    reclaim_batch_size: int = 10
    scan_interval: float = 1.0
    handler_timeout_ms: int = 10000

    def __post_init__(self):
        if not 1 <= self.max_attempts <= 20 or len(self.retry_delays) < self.max_attempts - 1:
            raise ValueError("Retry delays must cover max attempts minus one")
        if any(not 0 < delay <= 86400 for delay in self.retry_delays):
            raise ValueError("Retry delays must be positive and at most 86400 seconds")
        if not 1 <= self.reclaim_batch_size <= 100 or not isfinite(self.scan_interval) or self.scan_interval <= 0:
            raise ValueError("Invalid reclaim batch size or scan interval")
        if not 0 < self.handler_timeout_ms < self.reclaim_idle_ms:
            raise ValueError("Handler timeout must be below the reclaim idle threshold")

    @classmethod
    def from_env(cls, redis_settings):
        settings = cls(
            max_attempts=int(os.getenv("STREAM_MAX_ATTEMPTS", "5")),
            reclaim_idle_ms=int(os.getenv("STREAM_RECLAIM_IDLE_MS", "30000")),
            retry_delays=tuple(float(delay) for delay in os.getenv("STREAM_RETRY_DELAYS_SECONDS", "30,60,120,240").split(",")),
            reclaim_batch_size=int(os.getenv("STREAM_RECLAIM_BATCH_SIZE", "10")),
            scan_interval=float(os.getenv("STREAM_RECLAIM_INTERVAL_SECONDS", "1")),
            handler_timeout_ms=int(os.getenv("STREAM_HANDLER_TIMEOUT_MS", "10000")),
        )
        redis_budget = 1000 * (redis_settings.connect_timeout + redis_settings.socket_timeout)
        if settings.handler_timeout_ms + redis_budget >= settings.reclaim_idle_ms:
            raise ValueError("Handler and Redis timeout budgets must fit below reclaim idle")
        return settings


def _text(value):
    return value.decode("ascii") if isinstance(value, bytes) else value


def _safe_uuid(value):
    if isinstance(value, str) and len(value) in (32, 36):
        try:
            return str(UUID(value))
        except ValueError:
            pass
    return None


def _event_metadata(event):
    if not isinstance(event, dict):
        return {}
    metadata = {}
    for key in ("event_id", "correlation_id"):
        identifier = _safe_uuid(event.get(key))
        if identifier is not None:
            metadata[key] = identifier
    event_type = event.get("event_type")
    if isinstance(event_type, str) and event_type in EVENT_STREAMS:
        metadata["event_type"] = event_type
    version = event.get("event_version")
    if type(version) is int and 0 < version <= 2147483647:
        metadata["event_version"] = version
    return metadata


def _decode(fields, handlers):
    raw = fields.get(EVENT_FIELD, fields.get(EVENT_FIELD.encode("ascii")))
    try:
        event = deserialize_event(raw)
    except InvalidEventError as error:
        try:
            metadata = _event_metadata(json.loads(raw))
        except (ValueError, TypeError, RecursionError):
            metadata = {}
        return None, metadata, error.reason
    metadata = _event_metadata(event)
    if event["event_type"] not in handlers:
        return None, metadata, "unsupported_event_type"
    return event, metadata, None


class ReliableStreamConsumer(StreamConsumer):
    """Add retry state to Phase 3 delivery. processed_check reads the durable business ledger."""

    def __init__(self, client, *, store, policy, processed_check, **consumer_options):
        super().__init__(client, **consumer_options)
        self.store = store
        self.policy = policy
        self.processed_check = processed_check
        self._cursor = "0-0"
        self._next_scan = 0
        self._write_dlq = client.register_script(DLQ_SCRIPT)

    def consume_once(self, stop=None):
        recovered = 0
        if monotonic() >= self._next_scan:
            try:
                recovered = self.recover_once(stop)
            except SQLAlchemyError as error:
                self._log("stream_retry_store_unavailable", {"error_type": type(error).__name__})
                if stop is not None:
                    stop.wait(self.policy.scan_interval)
                return 0
            self._next_scan = monotonic() + self.policy.scan_interval
        if stop is not None and stop.is_set():
            return recovered
        return recovered + super().consume_once(stop)

    def recover_once(self, stop=None):
        """Process scheduled retries and advance the bounded XAUTOCLAIM cursor."""
        recovered = 0
        for entry_id in self.store.due(self.policy.reclaim_batch_size):
            if stop is not None and stop.is_set():
                return recovered
            recovered += self.process_entry(entry_id)
        if stop is not None and stop.is_set():
            return recovered
        cursor, entries, deleted = self.client.xautoclaim(
            self.stream, self.group, self.consumer_name, self.policy.reclaim_idle_ms,
            start_id=self._cursor, count=self.policy.reclaim_batch_size,
        )
        self._cursor = _text(cursor)
        for entry_id in deleted:
            self._log("stream_pending_source_missing", {"redis_entry_id": _text(entry_id)})
        for entry_id, fields in entries:
            if stop is not None and stop.is_set():
                break
            recovered += self.process_entry(entry_id, fields)
        return recovered

    def process_entry(self, entry_id, fields=None):
        entry_id = _text(entry_id)
        started = monotonic()
        context = {"redis_entry_id": entry_id}
        try:
            with self.store.guard(entry_id) as acquired:
                if not acquired:
                    return False
                return self._process_guarded(entry_id, fields, context, started)
        except (RedisError, SQLAlchemyError) as error:
            self._log("stream_processing_infrastructure_error", {
                **context, "reason_code": "redis_error" if isinstance(error, RedisError) else "retry_store_error",
                "error_type": type(error).__name__,
            }, started)
            return False

    def _process_guarded(self, entry_id, fields, context, started):
        row = self.store.load(entry_id)
        if row is not None:
            context["attempt"] = row["attempt_count"]
            if row["state"] == "retry" and row["next_retry_at"] > row["db_now"]:
                return False
            if row["state"] in ("ack", "dead"):
                if fields is not None and row["state"] == "ack":
                    _, metadata, _ = _decode(fields, self.handlers)
                    context.update(metadata)
                return self._finish(entry_id, row, context, started)

        # Once guarded, check that the entry remains pending and reset idle before handling it.
        claimed = self.client.xclaim(self.stream, self.group, self.consumer_name, 0, [entry_id], justid=fields is not None)
        if not claimed:
            if row is not None:
                self.store.save(entry_id, state="orphaned", attempt_count=row["attempt_count"],
                                reason_code="source_not_pending", next_retry_at=None)
            return False
        fields = claimed[0][1] if fields is None else fields
        event, metadata, invalid_reason = _decode(fields, self.handlers)
        context.update(metadata)
        prior_attempts = row["attempt_count"] if row else 0

        if invalid_reason:
            return self._fail(entry_id, max(1, prior_attempts), invalid_reason, context, started, terminal=True)
        if prior_attempts >= self.policy.max_attempts:
            if self.processed_check(event):
                return self._succeed(entry_id, prior_attempts, "duplicate", context, started)
            return self._fail(entry_id, prior_attempts, "attempt_interrupted", context, started, terminal=True)

        attempt = prior_attempts + 1
        context["attempt"] = attempt
        self.store.save(entry_id, state="running", attempt_count=attempt, next_retry_at=None)
        try:
            outcome = self.handlers[event["event_type"]](event)
        except PermanentEventError:
            return self._fail(entry_id, attempt, "permanent_handler_error", context, started, terminal=True)
        except TransientEventError:
            return self._fail(entry_id, attempt, "transient_handler_error", context, started)
        except SQLAlchemyError:
            return self._fail(entry_id, attempt, "database_error", context, started)
        except RedisError:
            return self._fail(entry_id, attempt, "redis_handler_error", context, started)
        except Exception:
            return self._fail(entry_id, attempt, "handler_error", context, started)
        if outcome not in ("processed", "duplicate"):
            return self._fail(entry_id, attempt, "invalid_handler_outcome", context, started, terminal=True)
        return self._succeed(entry_id, attempt, outcome, context, started)

    def _fail(self, entry_id, attempt, reason, context, started, *, terminal=False):
        terminal = terminal or attempt >= self.policy.max_attempts
        context.update(attempt=attempt, reason_code=reason)
        if terminal:
            metadata = {
                "source_stream": self.stream, "consumer_group": self.group, "source_entry_id": entry_id,
                "attempt_count": attempt, "reason_code": reason,
                **{key: context[key] for key in ("event_id", "correlation_id", "event_type", "event_version")
                   if key in context},
            }
            self.store.fail(entry_id, attempt=attempt, reason=reason, metadata=metadata)
            return self._finish(entry_id, self.store.load(entry_id), context, started)
        self.store.fail(entry_id, attempt=attempt, reason=reason, delay=self.policy.retry_delays[attempt - 1])
        self._log("stream_retry_scheduled", {**context, "outcome": "retry"}, started)
        return False

    def _succeed(self, entry_id, attempt, outcome, context, started):
        context["attempt"] = attempt
        self.store.save(entry_id, state="ack", attempt_count=attempt, next_retry_at=None)
        return self._ack(entry_id, context, started, outcome)

    def _finish(self, entry_id, row, context, started):
        if row["state"] == "dead":
            metadata = row["dlq_metadata"]
            context.update({key: metadata[key] for key in ("event_id", "correlation_id", "event_type", "reason_code")
                            if key in metadata})
            stream = dlq_stream(self.group)
            identity = json.dumps([self.stream, self.group, entry_id], separators=(",", ":"))
            dlq_id = self._write_dlq(keys=[stream, f"{stream}:source-index"],
                                     args=[identity, json.dumps(metadata, separators=(",", ":"))])
            context["dlq_entry_id"] = _text(dlq_id)
            return self._ack(entry_id, context, started, "dead_lettered")
        return self._ack(entry_id, context, started, "durable_ack_recovery")

    def _ack(self, entry_id, context, started, outcome):
        acknowledged = self.client.xack(self.stream, self.group, entry_id)
        if acknowledged == 1:
            self._log("stream_event_acknowledged", {**context, "outcome": outcome}, started, logging.INFO)
        return acknowledged == 1

    def _log(self, message, context, started=None, level=logging.WARNING):
        if started is not None:
            context = {**context, "processing_ms": round((monotonic() - started) * 1000, 2)}
        logger.log(level, message, extra={**self.log_context, **context})
