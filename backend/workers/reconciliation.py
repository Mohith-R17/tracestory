"""Database-backed bounded retries and recovery, independent of Celery result storage."""
from datetime import timedelta
import random
from sqlalchemy import or_
from backend.config import MAX_ATTEMPTS, RETRY_MAX_SECONDS, OUTBOX_LEASE_SECONDS
from backend.database import SessionLocal
from backend.models import OutboxEvent, TraceProcessing
from backend.messaging.outbox import utcnow
from backend.services.processing import refresh_requests


def backoff(attempt):
    return min(RETRY_MAX_SECONDS, 2 ** min(attempt, 16)) + random.uniform(0, 1)


def record_failure(db, event, error, retryable):
    event.execution_attempts += 1
    event.last_error = error
    event.execution_until = event.execution_token = event.claimed_until = event.claim_token = None
    state = db.query(TraceProcessing).filter_by(trace_id=event.aggregate_id).with_for_update().one()
    # Never let old failures damage a later revision.
    current = state.data_revision == event.payload["revision"]
    if event.event_type == "explanation":
        current = current and state.enrichment_generation == event.payload.get("generation", 0)
    if current:
        state.retry_count = event.execution_attempts
        state.error_message, state.failed_stage, state.updated_at = error, event.event_type, utcnow()
    if retryable and event.execution_attempts < MAX_ATTEMPTS:
        event.status = "PENDING"
        event.next_attempt_at = utcnow() + timedelta(seconds=backoff(event.execution_attempts))
        if current and event.event_type == "explanation":
            state.enrichment_state = "RETRYING"
    else:
        event.status = "FAILED"
        if current:
            if event.event_type == "ingestion":
                state.ingestion_state = state.rca_state = "FAILED"
                refresh_requests(db, state.trace_id)
            else:
                # Persisted fallback remains a completed usable result.
                state.enrichment_state = "FAILED"


def fail_event(event_id, error, retryable=True, factory=SessionLocal, execution_token=None):
    with factory() as db:
        event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
        if execution_token is not None and event.execution_token not in {None, execution_token}:
            return
        if not event.processed_at and event.status != "FAILED":
            record_failure(db, event, error, retryable)
            db.commit()


def reconcile(factory=SessionLocal, limit=100):
    now = utcnow()
    with factory() as db:
        rows = db.query(OutboxEvent).filter(OutboxEvent.processed_at.is_(None),
            or_((OutboxEvent.status == "CLAIMED") & (OutboxEvent.claimed_until < now),
                (OutboxEvent.status == "DELIVERED") & (OutboxEvent.delivered_at < now - timedelta(seconds=OUTBOX_LEASE_SECONDS)))).order_by(OutboxEvent.event_id).with_for_update(skip_locked=True).limit(limit).all()
        count = 0
        for event in rows:
            if event.execution_until and event.execution_until > now:
                continue
            record_failure(db, event, "DeliveryOrWorkerLeaseExpired", True)
            count += 1
        db.commit()
        return count


def retry_failed(event_id, factory=SessionLocal):
    """Explicit operator action after correcting the cause; never retries obsolete results."""
    with factory() as db:
        event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
        state = db.query(TraceProcessing).filter_by(trace_id=event.aggregate_id).with_for_update().one()
        if event.status != "FAILED" or state.data_revision != event.payload["revision"]:
            raise ValueError("Only a failed event for the current revision can be retried")
        if event.event_type == "explanation" and state.enrichment_generation != event.payload.get("generation", 0):
            raise ValueError("Cannot retry an obsolete explanation generation")
        event.status, event.next_attempt_at = "PENDING", utcnow()
        event.attempts = event.execution_attempts = 0
        event.execution_until = event.execution_token = event.claimed_until = event.claim_token = None
        event.last_error = None
        state.retry_count = 0
        state.failed_stage = state.error_message = None
        if event.event_type == "ingestion":
            state.ingestion_state, state.rca_state = "ACCEPTED", "PENDING"
            refresh_requests(db, state.trace_id)
        else:
            state.enrichment_state = "PENDING"
        state.updated_at = utcnow()
        db.commit()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Reconcile abandoned work or explicitly retry a corrected failure")
    parser.add_argument("--retry-event")
    args = parser.parse_args()
    if args.retry_event:
        retry_failed(args.retry_event)
    else:
        reconcile()
