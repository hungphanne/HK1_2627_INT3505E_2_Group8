"""Redis Streams delivery and acknowledgement for durable event handlers."""
from dataclasses import dataclass
import logging
import os
import socket
from uuid import uuid4

from redis.exceptions import RedisError

from .redis_streams import (
    EVENT_FIELD, STREAM_GROUPS, InvalidEventError, RedisUnavailableError,
    deserialize_event, initialize_consumer_groups,
)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConsumerSettings:
    batch_size: int = 10
    block_ms: int = 1000

    @classmethod
    def from_env(cls, socket_timeout):
        try:
            settings = cls(
                batch_size=int(os.getenv("STREAM_CONSUMER_BATCH_SIZE", "10")),
                block_ms=int(os.getenv("STREAM_CONSUMER_BLOCK_MS", "1000")),
            )
        except ValueError:
            raise ValueError("Stream consumer settings must be integers") from None
        if settings.block_ms >= socket_timeout * 1000:
            raise ValueError("STREAM_CONSUMER_BLOCK_MS must be below the Redis socket timeout")
        return settings

    def __post_init__(self):
        if type(self.batch_size) is not int or not 1 <= self.batch_size <= 100:
            raise ValueError("STREAM_CONSUMER_BATCH_SIZE must be an integer between 1 and 100")
        if type(self.block_ms) is not int or not 1 <= self.block_ms <= 60000:
            raise ValueError("STREAM_CONSUMER_BLOCK_MS must be an integer between 1 and 60000")


class StreamConsumer:
    """Dispatch one stream. A handler returns processed or duplicate after durable commit."""

    def __init__(self, client, *, stream, handlers, settings, consumer_name=None):
        self.client = client
        self.stream = stream
        self.group = STREAM_GROUPS[stream]
        self.handlers = handlers
        self.settings = settings
        self.consumer_name = consumer_name or f"{socket.gethostname()}-{uuid4().hex}"
        self.log_context = {
            "redis_stream": self.stream, "consumer_group": self.group, "consumer_name": self.consumer_name,
        }

    def process_entry(self, entry_id, fields):
        """Process a delivered entry and return whether Redis confirmed its ACK."""
        if isinstance(entry_id, bytes):
            entry_id = entry_id.decode("ascii")
        context = {**self.log_context, "redis_entry_id": entry_id}
        try:
            event = deserialize_event(fields.get(EVENT_FIELD, fields.get(EVENT_FIELD.encode("ascii"))))
            handler = self.handlers.get(event["event_type"])
            if handler is None:
                raise InvalidEventError("Event type is not handled on this stream",
                                        reason="unsupported_event_type")
        except InvalidEventError as error:
            logger.warning("stream_event_rejected", extra={**context, "reason": error.reason})
            return False

        context.update(event_id=event["event_id"], event_type=event["event_type"])
        try:
            outcome = handler(event)
        except Exception as error:
            logger.error("stream_handler_failed", extra={**context, "error_type": type(error).__name__})
            return False
        if outcome not in ("processed", "duplicate"):
            logger.error("stream_handler_invalid_outcome", extra=context)
            return False

        try:
            acknowledged = self.client.xack(self.stream, self.group, entry_id)
        except RedisError as error:
            logger.warning("stream_ack_failed", extra={
                **context, "outcome": outcome, "error_type": type(error).__name__,
            })
            return False
        if acknowledged != 1:
            logger.warning("stream_ack_not_pending", extra={**context, "outcome": outcome})
            return False
        logger.info("stream_event_acknowledged", extra={**context, "outcome": outcome})
        return True

    def consume_once(self, stop=None):
        """Read one bounded batch of new entries. Unprocessed entries remain in the PEL."""
        batches = self.client.xreadgroup(
            self.group, self.consumer_name, {self.stream: ">"},
            count=self.settings.batch_size, block=self.settings.block_ms,
        )
        acknowledged = 0
        for _, entries in batches:
            for entry_id, fields in entries:
                if stop is not None and stop.is_set():
                    return acknowledged
                if self.process_entry(entry_id, fields):
                    acknowledged += 1
        return acknowledged

    def run(self, stop):
        initialized = False
        while not stop.is_set():
            try:
                if not initialized:
                    initialize_consumer_groups(self.client, stream=self.stream)
                    initialized = True
                if not stop.is_set():
                    self.consume_once(stop)
            except (RedisUnavailableError, RedisError) as error:
                initialized = False
                logger.warning("stream_consumer_redis_unavailable", extra={
                    **self.log_context, "error_type": type(error).__name__,
                })
                stop.wait(1)
