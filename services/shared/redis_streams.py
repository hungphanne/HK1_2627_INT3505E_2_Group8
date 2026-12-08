"""Shared Redis Streams transport for HotelGenie event envelopes."""
from dataclasses import dataclass, field
from functools import lru_cache
import json
import logging
from math import isfinite
import os
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError, ResponseError, TimeoutError
from redis.retry import Retry


logger = logging.getLogger(__name__)
EVENT_FIELD = "event"
BOOKING_STREAM = "hotelgenie:events:booking"
REVIEW_SUBMITTED_STREAM = "hotelgenie:events:review-submitted"
REVIEW_MODERATED_STREAM = "hotelgenie:events:review-moderated"
STREAM_GROUPS = MappingProxyType({
    BOOKING_STREAM: "booking-audit-v1",
    REVIEW_SUBMITTED_STREAM: "ai-moderation-v1",
    REVIEW_MODERATED_STREAM: "review-moderation-v1",
})
EVENT_STREAMS = MappingProxyType({
    "booking.created": BOOKING_STREAM,
    "booking.cancelled": BOOKING_STREAM,
    "review.submitted": REVIEW_SUBMITTED_STREAM,
    "review.moderated": REVIEW_MODERATED_STREAM,
})


class RedisConfigurationError(ValueError):
    """Invalid Redis environment configuration."""


class InvalidEventError(ValueError):
    """The input is not a valid JSON event envelope."""

    def __init__(self, message, *, reason="invalid_envelope"):
        super().__init__(message)
        self.reason = reason


class RedisUnavailableError(RuntimeError):
    """Redis could not complete an operation due to a connection failure."""


def _positive_timeout(name, value):
    try:
        timeout = float(value)
    except (ValueError, TypeError):
        raise RedisConfigurationError(f"{name} must be a positive number") from None
    if not isfinite(timeout) or timeout <= 0:
        raise RedisConfigurationError(f"{name} must be a positive number")
    return timeout


@dataclass(frozen=True)
class RedisSettings:
    url: str = field(repr=False)
    connect_timeout: float = 2.0
    socket_timeout: float = 5.0

    @classmethod
    def from_env(cls):
        return cls(
            url=os.getenv("REDIS_URL", ""),
            connect_timeout=_positive_timeout(
                "REDIS_CONNECT_TIMEOUT_SECONDS", os.getenv("REDIS_CONNECT_TIMEOUT_SECONDS", "2"),
            ),
            socket_timeout=_positive_timeout(
                "REDIS_SOCKET_TIMEOUT_SECONDS", os.getenv("REDIS_SOCKET_TIMEOUT_SECONDS", "5"),
            ),
        )

    def __post_init__(self):
        try:
            url = urlsplit(self.url)
            valid = url.scheme in {"redis", "rediss"} and url.hostname and (
                url.port is None or url.port > 0
            ) and (url.path in {"", "/"} or (
                url.path[1:].isascii() and url.path[1:].isdigit()
            )) and not url.query and not url.fragment
        except ValueError:
            valid = False
        if not valid:
            raise RedisConfigurationError(
                "REDIS_URL must be a redis:// or rediss:// URL without query options or fragments"
            )


def create_redis_client(settings=None, *, decode_responses=True):
    """Create a lazy, pooled client. Reuse it per process and close it on shutdown."""
    settings = settings if settings is not None else RedisSettings.from_env()
    return Redis.from_url(
        settings.url,
        socket_connect_timeout=_positive_timeout("REDIS_CONNECT_TIMEOUT_SECONDS", settings.connect_timeout),
        socket_timeout=_positive_timeout("REDIS_SOCKET_TIMEOUT_SECONDS", settings.socket_timeout),
        decode_responses=decode_responses,
        retry=Retry(NoBackoff(), 0),
    )


def dlq_stream(group):
    return f"hotelgenie:events:dlq:{group}"


@lru_cache(maxsize=len(EVENT_STREAMS))
def _validator(event_type):
    schema_dir = Path(__file__).resolve().parent / "event_schemas"
    if not schema_dir.is_dir():
        schema_dir = Path(__file__).resolve().parents[2] / "docs" / "contracts" / "events"
    schema = json.loads((schema_dir / f"{event_type}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def validate_event(event):
    event_type = event.get("event_type") if isinstance(event, dict) else None
    if not isinstance(event_type, str):
        raise InvalidEventError("Unsupported or missing event_type")
    if event_type not in EVENT_STREAMS:
        raise InvalidEventError("Unsupported or missing event_type", reason="unsupported_event_type")
    error = next(_validator(event_type).iter_errors(event), None)
    if error is not None:
        reason = "unsupported_event_version" if list(error.path) == ["event_version"] else "invalid_envelope"
        raise InvalidEventError(f"Event violates the {error.validator} schema rule", reason=reason)


def serialize_event(event):
    validate_event(event)
    try:
        return json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError):
        raise InvalidEventError("Event cannot be serialized as JSON") from None


def deserialize_event(raw_event):
    if not isinstance(raw_event, (str, bytes)):
        raise InvalidEventError("Redis event field must contain JSON text")
    try:
        event = json.loads(raw_event)
    except (ValueError, RecursionError):
        raise InvalidEventError("Invalid event JSON") from None
    validate_event(event)
    return event


def _redis_call(operation, stream, command, *args, **kwargs):
    try:
        return command(*args, **kwargs)
    except (ConnectionError, TimeoutError) as error:
        logger.warning("redis_stream_unavailable", extra={
            "redis_operation": operation, "redis_stream": stream,
            "redis_error_type": type(error).__name__,
        })
        raise RedisUnavailableError(f"Redis {operation} unavailable") from None


def initialize_consumer_groups(client, *, stream=None):
    """Create all groups, or only the group for the given stream, from 0-0."""
    groups = STREAM_GROUPS.items() if stream is None else ((stream, STREAM_GROUPS[stream]),)
    for stream_name, group in groups:
        try:
            _redis_call("xgroup_create", stream_name, client.xgroup_create,
                        stream_name, group, id="0-0", mkstream=True)
        except ResponseError as error:
            if not str(error).startswith("BUSYGROUP "):
                raise


def publish_event(client, event):
    """Publish to the stream for this event type and return the Redis entry ID."""
    raw_event = serialize_event(event)
    stream = EVENT_STREAMS[event["event_type"]]
    return _redis_call("xadd", stream, client.xadd, stream, {EVENT_FIELD: raw_event})
