"""End-to-end tests for moderation with Docker PostgreSQL and Redis."""
import json
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

import pytest

from services.shared.redis_streams import deserialize_event
from test_core_api import PROJECT, account, catalog, command, http, sql, verify_isolated_gateway
from test_review_api import fetch_outbox_event, seed_review_booking

SUBMITTED = "hotelgenie:events:review-submitted"
MODERATED = "hotelgenie:events:review-moderated"
GROUP = "ai-moderation-v1"
DLQ = f"hotelgenie:events:dlq:{GROUP}"
pytestmark = pytest.mark.skipif(not PROJECT.startswith("hotelgenie-phase2-mod-"),
                                reason="Requires a disposable moderation Compose project")


def redis(*args):
    return json.loads(command("exec", "-T", "redis", "redis-cli", "--json", *args))


def wait_for(read, predicate, message):
    deadline = monotonic() + 25
    while monotonic() < deadline:
        value = read()
        if predicate(value):
            return value
        sleep(0.2)
    pytest.fail(message)


def submit(account, catalog, content):
    _, token = account
    hotel, _ = catalog
    _, review, _ = http("POST", "/api/v1/reviews", 201, token=token,
                        body={"booking_id": seed_review_booking(account, catalog, -12, -11),
                              "hotel_id": hotel["id"], "rating": 5, "content": content})
    assert review["moderation_status"] == "pending"
    return UUID(review["id"])


def moderation_status(review_id):
    return sql(f"SELECT moderation_status FROM review.reviews WHERE id='{review_id}'")


def submitted_entry(review_id):
    source = fetch_outbox_event(review_id)
    for entry_id, fields in redis("XRANGE", SUBMITTED, "-", "+"):
        if len(fields) == 2 and fields[0] == "event":
            if json.loads(fields[1]).get("event_id") == source["event_id"]:
                return entry_id
    return None


def assert_one_result(review_id):
    source = fetch_outbox_event(review_id)
    assert sql(f"""
        SELECT count(*) FROM ai.processed_events
        WHERE consumer_name='{GROUP}' AND event_id='{UUID(source["event_id"])}'
    """) == "1"
    assert sql(f"SELECT count(*) FROM ai.outbox WHERE aggregate_id='{review_id}'") == "1"
    matches = []
    for _, fields in redis("XRANGE", MODERATED, "-", "+"):
        event = deserialize_event(fields[1])
        if event["payload"]["review_id"] == str(review_id):
            matches.append(event)
    event, = matches
    assert event["correlation_id"] == source["correlation_id"]
    assert event["payload"]["submission_event_id"] == source["event_id"]
    assert event["payload"]["submission_version"] == source["payload"]["submission_version"]
    assert sql(f"""SELECT count(*) FROM review.processed_events
        WHERE consumer_name='review-moderation-v1' AND event_id='{UUID(event["event_id"])}'""") == "1"


@pytest.fixture
def manual_ai():
    command("--profile", "moderation", "stop", "ai-worker")
    try:
        yield
    finally:
        command("--profile", "moderation", "start", "ai-worker")


def probe(mode, *args):
    source = Path(__file__).with_name("moderation_worker_probe.py").read_text(encoding="utf-8")
    output = command("exec", "-T", "ai-service", "python", "-", mode, *args, source=source)
    return json.loads(output.splitlines()[-1])


def test_gateway_to_approved_and_rejected(account, catalog):
    approved = submit(account, catalog, "Excellent stay")
    rejected = submit(account, catalog, "scam")
    for review_id, status in ((approved, "approved"), (rejected, "rejected")):
        wait_for(lambda: moderation_status(review_id), lambda value: value == status, f"Expected {status}")
        assert_one_result(review_id)
    hotel, _ = catalog
    _, data, _ = http("GET", f"/api/v1/hotels/{hotel['id']}/reviews?per_page=100")
    visible = {review["id"] for review in data["data"]}
    assert str(approved) in visible and str(rejected) not in visible


def test_ack_loss_and_duplicate_skip_provider(account, catalog, manual_ai):
    review_id = submit(account, catalog, "Good service")
    entry_id = wait_for(lambda: submitted_entry(review_id), bool, "Review relay did not publish")

    assert probe("lose_ack") == {"provider_calls": 1, "acks": 0}
    assert redis("XPENDING", SUBMITTED, GROUP)[0] == 1
    wait_for(lambda: moderation_status(review_id), lambda value: value == "approved", "Commit was lost")
    assert probe("recover", entry_id) == {"provider_calls": 0, "acks": 1}

    source = fetch_outbox_event(review_id)
    redis("XADD", SUBMITTED, "*", "event", json.dumps(source))
    assert probe("consume") == {"provider_calls": 0, "acks": 1}
    assert redis("XPENDING", SUBMITTED, GROUP)[0] == 0
    assert_one_result(review_id)


def test_retry_survives_restart_and_dlq_is_idempotent(account, catalog, manual_ai):
    review_id = submit(account, catalog, "Good room")
    entry_id = wait_for(lambda: submitted_entry(review_id), bool, "Review relay did not publish")
    assert probe("retry") == {"provider_calls": 1, "acks": 0}

    retry_sql = f"FROM ai.stream_retry WHERE entry_id='{entry_id}' AND consumer_group='{GROUP}'"
    assert sql(f"SELECT state || ':' || attempt_count {retry_sql}") == "retry:1"
    assert moderation_status(review_id) == "pending"
    wait_for(lambda: sql(f"SELECT (next_retry_at <= clock_timestamp())::int {retry_sql}"),
             lambda value: value == "1", "Persisted retry did not become due")
    assert probe("recover") == {"provider_calls": 1, "acks": 1}
    assert sql(f"SELECT state || ':' || attempt_count {retry_sql}") == "ack:2"
    wait_for(lambda: moderation_status(review_id), lambda value: value == "approved", "Retry failed")
    assert_one_result(review_id)

    bad_entry = redis("XADD", SUBMITTED, "*", "event", '{"payload":{"content":"private test data"}}')
    assert probe("lose_ack") == {"provider_calls": 0, "acks": 0}
    assert probe("recover", bad_entry) == {"provider_calls": 0, "acks": 1}
    records = []
    for _, fields in redis("XRANGE", DLQ, "-", "+"):
        key, body = fields
        assert key == "metadata"
        record = json.loads(body)
        if record.get("source_entry_id") == bad_entry:
            records.append(record)
    record, = records
    assert record["source_stream"] == SUBMITTED and record["consumer_group"] == GROUP
    assert record["attempt_count"] == 1 and record["reason_code"] == "invalid_envelope"
    assert "payload" not in record and "private test data" not in str(record)
    assert redis("HLEN", DLQ + ":source-index") == 1
    assert redis("XPENDING", SUBMITTED, GROUP)[0] == 0


def test_retry_tables_keep_service_ownership():
    for owner, other in (("review", "ai"), ("ai", "review")):
        assert sql(f"""
            SELECT has_table_privilege('hg_{owner}', '{owner}.stream_retry', 'INSERT')::int
                || ':' || has_table_privilege('hg_{other}', '{owner}.stream_retry', 'INSERT')::int
                || ':' || has_schema_privilege('hg_{owner}', '{owner}', 'CREATE')::int
        """) == "1:0:0"



def test_provider_exhaustion_dead_letters_without_outbox(account, catalog, manual_ai):
    review_id = submit(account, catalog, "Good staff")
    entry_id = wait_for(lambda: submitted_entry(review_id), bool, "Review relay did not publish")
    assert probe("terminal_retry") == {"provider_calls": 1, "acks": 0}
    retry_sql = f"FROM ai.stream_retry WHERE entry_id='{entry_id}' AND consumer_group='{GROUP}'"
    wait_for(lambda: sql(f"SELECT (next_retry_at <= clock_timestamp())::int {retry_sql}"),
             lambda value: value == "1", "Persisted retry did not become due")

    assert probe("terminal_recover") == {"provider_calls": 1, "acks": 1}
    assert sql(f"SELECT state || ':' || attempt_count {retry_sql}") == "dead:2"
    assert sql(f"SELECT count(*) FROM ai.outbox WHERE aggregate_id='{review_id}'") == "0"
    assert moderation_status(review_id) == "pending"
    metadata = [json.loads(fields[1]) for _, fields in redis("XRANGE", DLQ, "-", "+")
                if fields[0] == "metadata"]
    record, = [item for item in metadata if item["source_entry_id"] == entry_id]
    assert record["event_id"] == fetch_outbox_event(review_id)["event_id"]
    assert record["reason_code"] == "transient_handler_error"
    assert record["attempt_count"] == 2
    assert "payload" not in record
    assert redis("XPENDING", SUBMITTED, GROUP)[0] == 0


def test_ai_relay_preserves_event_uuid_after_redis_failure(account, catalog):
    command("--profile", "moderation", "stop", "ai-relay")
    try:
        review_id = submit(account, catalog, "Excellent room")
        table = f"FROM ai.outbox WHERE aggregate_id='{review_id}'"
        event_id = wait_for(lambda: sql(f"SELECT id {table}"), bool, "AI outbox did not commit")

        assert probe("relay_drop") == {"redis_unavailable": True}
        assert sql(f"SELECT id || ':' || (published_at IS NULL)::int {table}") == f"{event_id}:1"
        assert moderation_status(review_id) == "pending"

        assert probe("relay_recover") == {"scanned": 1}
        assert sql(f"SELECT id || ':' || (published_at IS NOT NULL)::int {table}") == f"{event_id}:1"
        wait_for(lambda: moderation_status(review_id), lambda value: value == "approved",
                 "Review consumer did not apply the recovered event")
        assert_one_result(review_id)
    finally:
        command("--profile", "moderation", "start", "ai-relay")
