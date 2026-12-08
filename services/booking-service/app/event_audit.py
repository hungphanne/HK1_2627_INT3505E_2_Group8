"""Persist Booking event metadata and claim its UUID in one transaction."""
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert


class BookingEventAudit:
    def __init__(self, session_factory, model, group, timeout_ms=None):
        self.session_factory = session_factory
        self.model = model
        self.group = group
        self.timeout_ms = timeout_ms

    def _set_timeout(self, session):
        if self.timeout_ms is not None:
            session.execute(select(func.set_config("statement_timeout", str(self.timeout_ms), True)))

    def was_processed(self, event):
        with self.session_factory.begin() as session:
            self._set_timeout(session)
            return session.scalar(select(self.model.event_id).where(
                self.model.consumer_group == self.group, self.model.event_id == event["event_id"],
            )) is not None

    def __call__(self, event):
        statement = insert(self.model).values(
            consumer_group=self.group,
            event_id=event["event_id"],
            event_type=event["event_type"],
            correlation_id=event["correlation_id"],
        ).on_conflict_do_nothing(
            index_elements=["consumer_group", "event_id"],
        ).returning(self.model.event_id)
        with self.session_factory.begin() as session:
            self._set_timeout(session)
            inserted = session.scalar(statement)
        return "duplicate" if inserted is None else "processed"
