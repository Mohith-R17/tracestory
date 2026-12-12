"""Portable atomic inserts; PostgreSQL row locks serialize trace revisions."""
from datetime import datetime, timezone
import hashlib
import json
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from backend.models import OutboxEvent


def utcnow():
    # Existing schema uses naive timestamps; consistently store UTC.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def insert_once(db, model, values, keys):
    dialect = db.get_bind().dialect.name
    if dialect not in {"sqlite", "postgresql"}:
        raise RuntimeError("TraceStory requires PostgreSQL or SQLite for isolated development")
    statement = (pg_insert if dialect == "postgresql" else sqlite_insert)(model).values(**values)
    # psycopg does not consistently expose INSERT rowcount; RETURNING is unambiguous.
    result = db.execute(statement.on_conflict_do_nothing(index_elements=keys).returning(*model.__table__.primary_key.columns))
    return result.first() is not None


def enqueue(db, kind, trace_id, revision, due=None, discriminator=None, extra=None):
    identity = [kind, trace_id, revision]
    if discriminator is not None:
        identity.append(discriminator)
    event_id = digest(identity)
    insert_once(db, OutboxEvent, dict(event_id=event_id, event_type=kind, aggregate_id=trace_id,
        payload={"trace_id": trace_id, "revision": revision, **(extra or {})}, status="PENDING", attempts=0,
        execution_attempts=0, next_attempt_at=due or utcnow()), ["event_id"])
    return event_id
