"""Durable execution claims, shared by both workers and failure recovery."""
from datetime import timedelta
from uuid import uuid4
from backend.config import MAX_ATTEMPTS, OUTBOX_LEASE_SECONDS
from backend.database import SessionLocal
from backend.messaging.outbox import utcnow
from backend.models import OutboxEvent, TraceProcessing
from backend.services.trace_assembly import ready_at


def satisfied(event, state):
    revision = event.payload["revision"]
    if state.data_revision != revision:
        return True
    if event.event_type == "ingestion":
        return state.analysis_revision >= revision
    generation = event.payload.get("generation", 0)
    return (generation != state.enrichment_generation or
            (state.enrichment_revision == revision and state.enrichment_completed_generation >= generation))


def finish(event):
    event.status, event.processed_at = "COMPLETED", utcnow()
    event.execution_token = event.execution_until = event.claim_token = event.claimed_until = None


def acquire(event_id, factory=SessionLocal):
    """Check due time and ownership atomically; commit starts before any expensive work."""
    now = utcnow()
    with factory() as db:
        event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
        state = db.query(TraceProcessing).filter_by(trace_id=event.aggregate_id).with_for_update().one()
        if event.processed_at or satisfied(event, state):
            was_done = bool(event.processed_at)
            finish(event); db.commit()
            return None, {"duplicate": True} if was_done else {"stale": True}
        if event.status == "FAILED":
            return None, {"duplicate": True}
        if event.execution_until and event.execution_until > now:
            return None, {"duplicate": True}
        if event.execution_token:
            from backend.workers.reconciliation import record_failure
            record_failure(db, event, "ExecutionLeaseExpired", True)
            db.commit()
            return None, {"deferred": True}
        if event.next_attempt_at > now:
            return None, {"deferred": True}
        if event.event_type == "ingestion" and ready_at(state) > now:
            event.status, event.next_attempt_at = "PENDING", ready_at(state)
            event.claim_token = event.claimed_until = None
            state.ingestion_state, state.updated_at = "PROCESSING", now
            from backend.services.processing import refresh_requests
            refresh_requests(db, state.trace_id)
            db.commit()
            return None, {"assembling": True}
        if event.execution_starts >= MAX_ATTEMPTS:
            from backend.workers.reconciliation import record_failure
            record_failure(db, event, "ExecutionBudgetExhausted", False)
            db.commit()
            return None, {"failed": True}
        token = str(uuid4())
        event.execution_starts += 1
        event.last_started_at = now
        event.execution_token, event.execution_until = token, now + timedelta(seconds=OUTBOX_LEASE_SECONDS)
        event.status = "RUNNING"
        event.claim_token = event.claimed_until = None
        if event.event_type == "ingestion":
            state.ingestion_state, state.rca_state = "PROCESSING", "PROCESSING"
        else:
            state.enrichment_state = "PROCESSING"
        state.updated_at = now
        db.commit()
        return token, None


def owns(event, token):
    return event.execution_token == token and event.execution_until is not None and event.execution_until > utcnow()
