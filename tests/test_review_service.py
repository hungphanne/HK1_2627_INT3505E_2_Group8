"""Review behavior on SQLite; PostgreSQL locking still needs stack verification."""
from datetime import datetime, timezone
from email.message import Message
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Column, DateTime, Integer, JSON, String, Table, Uuid, create_engine, event, func, select
from sqlalchemy.orm import registry, sessionmaker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))
SPEC = importlib.util.spec_from_file_location(
    "review_test_app", ROOT / "services/review-service/app/__init__.py",
    submodule_search_locations=[str(ROOT / "services/review-service/app")])
review_app = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = review_app
SPEC.loader.exec_module(review_app)
routes = sys.modules["review_test_app.api.routes"]
events = sys.modules["review_test_app.events"]
hotel_client = sys.modules["review_test_app.hotel_client"]

from shared.security import issue_jwt
from shared.validation import InputError

HOTEL = str(uuid4())


@pytest.fixture
def setup(monkeypatch):
    mapping = registry()
    now = lambda: datetime.now(timezone.utc)
    definitions = {
        "Review": Table("reviews", mapping.metadata,
                        Column("id", Uuid, primary_key=True), Column("user_id", Uuid), Column("hotel_id", Uuid),
                        Column("booking_id", Uuid, unique=True), Column("rating", Integer), Column("content", String), Column("submission_version", Integer),
                        Column("moderation_status", String), Column("sentiment", String),
                        Column("moderation_reason", String), Column("created_at", DateTime(timezone=True), default=now),
                        Column("moderated_at", DateTime(timezone=True))),
        "Outbox": Table("outbox", mapping.metadata,
                        Column("id", Uuid, primary_key=True), Column("aggregate_id", Uuid),
                        Column("event_type", String), Column("event_version", Integer),
                        Column("correlation_id", Uuid), Column("created_at", DateTime(timezone=True)),
                        Column("payload", JSON)),
        "ProcessedEvent": Table("processed_events", mapping.metadata,
                                Column("consumer_name", String, primary_key=True),
                                Column("event_id", Uuid, primary_key=True)),
    }
    orm = {}
    for name, table in definitions.items():
        orm[name] = type(name, (), {})
        mapping.map_imperatively(orm[name], table)
    engine = create_engine("sqlite://")
    mapping.metadata.create_all(engine)
    db = SimpleNamespace(orm=orm, session=sessionmaker(engine))
    app = review_app.create_app({"TESTING": True, "JWT_SECRET": "r" * 32, "INTERNAL_JWT_SECRET": "i" * 32})
    app.extensions["data"].engine.dispose()
    app.extensions["data"] = db
    monkeypatch.setattr(routes, "require_hotel", lambda hotel_id: None)
    monkeypatch.setattr(routes, "require_eligible_booking", lambda booking_id, hotel_id: None)
    user = uuid4()
    with app.app_context():
        token = issue_jwt(user)
    client = app.test_client()
    yield SimpleNamespace(app=app, db=db, client=client, user=user,
                          headers={"Authorization": f"Bearer {token}"})
    engine.dispose()


def submit(ctx, **changes):
    return ctx.client.post("/api/v1/reviews", headers=ctx.headers,
                           json=dict({"hotel_id": HOTEL, "booking_id": str(uuid4()), "rating": 4, "content": "Phòng sạch"}, **changes))


def moderation(ctx, review_id, **changes):
    with ctx.db.session() as session:
        outbox = session.scalar(select(ctx.db.orm["Outbox"]).where(
            ctx.db.orm["Outbox"].aggregate_id == UUID(review_id)))
        payload = dict(review_id=review_id, submission_event_id=str(outbox.id), submission_version=1,
                       sentiment="positive", moderation_status="approved", reason="Hợp lệ")
    payload.update(changes)
    return dict(event_id=str(uuid4()), event_type="review.moderated", event_version=1,
                occurred_at=datetime.now(timezone.utc).isoformat(), correlation_id=str(uuid4()),
                producer="ai-service", payload=payload)


def count(ctx, name):
    with ctx.db.session() as session:
        return session.scalar(select(func.count()).select_from(ctx.db.orm[name]))


def test_pending_owner_outbox_and_public_visibility(setup):
    ctx = setup
    response = submit(ctx)
    assert response.status_code == 201
    body = response.get_json()
    assert body["user_id"] == str(ctx.user)
    assert body["moderation_status"] == "pending" and body["sentiment"] is None
    with ctx.db.session() as session:
        outbox = session.scalar(select(ctx.db.orm["Outbox"]))
        assert outbox.payload["review_id"] == body["id"]
        assert outbox.payload["content"] == body["content"]
        assert str(outbox.correlation_id) == response.headers["X-Request-ID"]
    assert ctx.client.get(f"/api/v1/hotels/{HOTEL}/reviews").json["pagination"]["total"] == 0
    message = moderation(ctx, body["id"])
    assert events.apply_moderation(ctx.db, message) == "applied"
    assert events.apply_moderation(ctx.db, message) == "duplicate"
    public = ctx.client.get(f"/api/v1/hotels/{HOTEL}/reviews").json
    assert public["pagination"]["total"] == 1
    assert public["data"][0]["moderation_status"] == "approved"
    assert count(ctx, "ProcessedEvent") == 1


@pytest.mark.parametrize("changes,status", [
    ({"rating": True}, 422), ({"rating": 0}, 422), ({"rating": 6}, 422), ({"rating": 2.5}, 422),
    ({"content": "  "}, 422), ({"content": "a" * 3001}, 422), ({"content": "\x00"}, 422),
    ({"content": "\ud800"}, 422), ({"content": None}, 422), ({"hotel_id": "bad"}, 400),
    ({"user_id": str(uuid4())}, 400), ({"moderation_status": "approved"}, 400),
])
def test_invalid_input_does_not_write(setup, changes, status):
    assert submit(setup, **changes).status_code == status
    assert count(setup, "Review") == count(setup, "Outbox") == 0


@pytest.mark.parametrize("length", [1, 3000])
def test_review_content_accepts_contract_boundaries(setup, length):
    content = "a" * length
    response = submit(setup, content=content)
    assert response.status_code == 201
    assert response.get_json()["content"] == content
    assert count(setup, "Review") == count(setup, "Outbox") == 1


def test_auth_required(setup):
    assert setup.client.post("/api/v1/reviews", json={}).status_code == 401
    assert setup.client.post("/api/v1/reviews", headers={"Authorization": "Bearer invalid"}, json={}).status_code == 401


def test_legacy_review_has_no_booking_association(setup):
    review_id = UUID(submit(setup).json["id"])
    with setup.db.session.begin() as session:
        session.get(setup.db.orm["Review"], review_id).booking_id = None
    history = setup.client.get("/api/v1/reviews/me", headers=setup.headers).json["data"]
    assert history[0]["booking_id"] is None
    assert history[0]["id"] == str(review_id)


def test_outbox_failure_rolls_back_review(setup):
    def fail(*args):
        raise RuntimeError("Injected outbox failure")
    model = setup.db.orm["Outbox"]
    event.listen(model, "before_insert", fail)
    try:
        assert submit(setup).status_code == 500
    finally:
        event.remove(model, "before_insert", fail)
    assert count(setup, "Review") == 0


@pytest.mark.parametrize("status", ["flagged", "rejected"])
def test_nonapproved_hidden_and_conflicting_results_ignored(setup, status):
    review_id = submit(setup).json["id"]
    assert events.apply_moderation(setup.db, moderation(setup, review_id, moderation_status=status)) == "applied"
    assert events.apply_moderation(setup.db, moderation(setup, review_id)) == "stale"
    assert setup.client.get(f"/api/v1/hotels/{HOTEL}/reviews").json["data"] == []


def test_wrong_submission_and_invalid_event_do_not_consume(setup):
    review_id = submit(setup).json["id"]
    for changes in ({"submission_event_id": str(uuid4())}, {"submission_version": 2}):
        with pytest.raises(ValueError):
            events.apply_moderation(setup.db, moderation(setup, review_id, **changes))
    message = moderation(setup, review_id)
    message["producer"] = "untrusted"
    with pytest.raises(Exception) as error:
        events.apply_moderation(setup.db, message)
    assert error.type.__name__ == "ValidationError"
    assert count(setup, "ProcessedEvent") == 0


def test_pagination_filters_and_limits(setup):
    for _ in range(3):
        review_id = submit(setup).json["id"]
        events.apply_moderation(setup.db, moderation(setup, review_id))
    first = setup.client.get(f"/api/v1/hotels/{HOTEL}/reviews?per_page=2").json
    second = setup.client.get(f"/api/v1/hotels/{HOTEL}/reviews?per_page=2&page=2").json
    assert first["pagination"] == {"page": 1, "per_page": 2, "total": 3, "total_pages": 2}
    assert len(second["data"]) == 1
    assert {r["id"] for r in first["data"]}.isdisjoint(r["id"] for r in second["data"])
    huge_page = 10**25
    beyond = setup.client.get(f"/api/v1/hotels/{HOTEL}/reviews?page={huge_page}&per_page=20")
    assert beyond.status_code == 200
    assert beyond.json == {"data": [], "pagination": {"page": huge_page, "per_page": 20, "total": 3, "total_pages": 1}}
    for query in ("per_page=101", "page=0", "page=1&page=2", "moderation_status=pending"):
        assert setup.client.get(f"/api/v1/hotels/{HOTEL}/reviews?{query}").status_code == 400


@pytest.mark.parametrize("status,body,content_type,expected", [
    (200, {"id": HOTEL}, "application/json", None),
    (404, {"status": 404, "code": "NOT_FOUND"}, "application/problem+json", 404),
    (200, {"id": str(uuid4())}, "application/json", 500),
    (503, {}, "application/json", 500),
    (200, {"id": HOTEL}, "text/html", 500),
])
def test_hotel_client_checks_response(monkeypatch, status, body, content_type, expected):
    headers = Message()
    headers["Content-Type"] = content_type
    response = SimpleNamespace(status=status, headers=headers, read=lambda size: json.dumps(body).encode())
    connection = SimpleNamespace(request=lambda *a, **k: None, getresponse=lambda: response, close=lambda: None)
    monkeypatch.setattr(hotel_client.http.client, "HTTPConnection", lambda *a, **k: connection)
    if expected is None:
        hotel_client.require_hotel(UUID(HOTEL))
    else:
        with pytest.raises(InputError) as error:
            hotel_client.require_hotel(UUID(HOTEL))
        assert error.value.status == expected


def test_hotel_failure_does_not_persist(setup, monkeypatch):
    def fail(hotel_id):
        raise InputError(500, "DEPENDENCY_UNAVAILABLE", "Hotel unavailable")
    monkeypatch.setattr(routes, "require_hotel", fail)
    assert submit(setup).status_code == 500
    assert count(setup, "Review") == 0


def test_moderation_failure_rolls_back_update_and_dedupe(setup):
    review_id = submit(setup).json["id"]
    message = moderation(setup, review_id)

    def fail(*args):
        raise RuntimeError("Injected dedupe persistence failure")

    model = setup.db.orm["ProcessedEvent"]
    event.listen(model, "before_insert", fail)
    try:
        with pytest.raises(RuntimeError):
            events.apply_moderation(setup.db, message)
    finally:
        event.remove(model, "before_insert", fail)
    with setup.db.session() as session:
        review = session.get(setup.db.orm["Review"], UUID(review_id))
        assert review.moderation_status == "pending" and review.moderated_at is None
    assert count(setup, "ProcessedEvent") == 0
    assert events.apply_moderation(setup.db, message) == "applied"


def test_old_version_does_not_update_new_submission(setup):
    review_id = submit(setup).json["id"]
    message = moderation(setup, review_id)
    with setup.db.session.begin() as session:
        session.get(setup.db.orm["Review"], UUID(review_id)).submission_version = 2
    assert events.apply_moderation(setup.db, message) == "stale"
    assert setup.client.get(f"/api/v1/hotels/{HOTEL}/reviews").json["data"] == []


def test_other_review_submission_cannot_approve(setup):
    first, second = submit(setup).json["id"], submit(setup).json["id"]
    message = moderation(setup, first)
    message["payload"]["review_id"] = second
    with pytest.raises(ValueError):
        events.apply_moderation(setup.db, message)
    assert count(setup, "ProcessedEvent") == 0


def test_missing_review_and_unsupported_version_do_not_consume(setup):
    review_id = submit(setup).json["id"]
    missing = moderation(setup, review_id)
    missing["payload"]["review_id"] = str(uuid4())
    with pytest.raises(ValueError, match="not available"):
        events.apply_moderation(setup.db, missing)

    unsupported = moderation(setup, review_id)
    unsupported["event_version"] = 2
    with pytest.raises(Exception) as error:
        events.apply_moderation(setup.db, unsupported)
    assert error.type.__name__ == "ValidationError"
    assert count(setup, "ProcessedEvent") == 0


def test_missing_hotel_returns_problem_404_without_persisting(setup, monkeypatch):
    def not_found(hotel_id):
        raise InputError(404, "NOT_FOUND", "Hotel not found")

    monkeypatch.setattr(routes, "require_hotel", not_found)
    post_response = submit(setup)
    assert post_response.status_code == 404
    assert post_response.mimetype == "application/problem+json"
    assert post_response.get_json()["code"] == "NOT_FOUND"

    get_response = setup.client.get(f"/api/v1/hotels/{HOTEL}/reviews")
    assert get_response.status_code == 404
    assert get_response.mimetype == "application/problem+json"
    assert get_response.get_json()["code"] == "NOT_FOUND"
    assert count(setup, "Review") == count(setup, "Outbox") == 0
