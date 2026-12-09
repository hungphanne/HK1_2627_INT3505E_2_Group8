"""PostgreSQL retry state for one service-owned Redis stream consumer."""
from contextlib import contextmanager
from datetime import timedelta
import json

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert


class StreamRetryStore:
    def __init__(self, session_factory, table, stream, group):
        self.session_factory = session_factory
        self.table = table
        self.stream = stream
        self.group = group

    def scope(self):
        return self.table.c.stream == self.stream, self.table.c.consumer_group == self.group

    @contextmanager
    def guard(self, entry_id):
        # The outer transaction holds only the advisory lock. Retry updates and handler
        # transactions commit independently, so a process death leaves their markers durable.
        key = json.dumps([self.stream, self.group, entry_id], separators=(",", ":"))
        with self.session_factory.begin() as session:
            yield session.scalar(select(func.pg_try_advisory_xact_lock(func.hashtextextended(key, 0))))

    def load(self, entry_id):
        with self.session_factory() as session:
            statement = select(self.table, func.clock_timestamp().label("db_now")).where(
                *self.scope(), self.table.c.entry_id == entry_id,
            )
            return session.execute(statement).mappings().one_or_none()

    def due(self, limit):
        columns = self.table.c
        with self.session_factory() as session:
            return session.scalars(select(columns.entry_id).where(
                *self.scope(), columns.state == "retry", columns.next_retry_at <= func.clock_timestamp(),
            ).order_by(columns.next_retry_at, columns.entry_id).limit(limit)).all()

    def save(self, entry_id, *, state, attempt_count, **changes):
        values = dict(state=state, attempt_count=attempt_count, **changes)
        statement = insert(self.table).values(
            stream=self.stream, consumer_group=self.group, entry_id=entry_id, **values,
        ).on_conflict_do_update(
            index_elements=["stream", "consumer_group", "entry_id"], set_=values,
        )
        with self.session_factory.begin() as session:
            session.execute(statement)

    def fail(self, entry_id, *, attempt, reason, delay=None, metadata=None):
        with self.session_factory() as session:
            failure_at = session.scalar(select(func.clock_timestamp()))
        row = self.load(entry_id)
        first_failure = row["first_failed_at"] if row else None
        if metadata is not None:
            metadata = {**metadata, "failed_at": failure_at.isoformat()}
        self.save(
            entry_id, state="retry" if delay is not None else "dead", attempt_count=attempt,
            reason_code=reason, first_failed_at=first_failure or failure_at, last_failed_at=failure_at,
            next_retry_at=failure_at + timedelta(seconds=delay) if delay is not None else None,
            dlq_metadata=metadata,
        )
