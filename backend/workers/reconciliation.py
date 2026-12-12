"""Separate durable execution failures from recoverable publication/queue waiting."""
from datetime import timedelta
import random
from sqlalchemy import or_, and_, func
from backend.config import MAX_ATTEMPTS, RETRY_MAX_SECONDS, OUTBOX_LEASE_SECONDS
from backend.database import SessionLocal
from backend.models import OutboxEvent, TraceProcessing
from backend.messaging.outbox import utcnow
from backend.services.processing import refresh_requests
from backend.workers.ownership import satisfied, finish


def backoff(attempt):
    return min(RETRY_MAX_SECONDS, 2 ** min(attempt, 16)) + random.uniform(0, 1)


def record_failure(db, event, error, retryable):
    state = db.query(TraceProcessing).filter_by(trace_id=event.aggregate_id).with_for_update().one()
    if event.processed_at or satisfied(event, state):
        finish(event)
        return
    event.execution_failures += 1
    event.execution_attempts = event.execution_failures  # compatibility with earlier operational readers
    event.last_error = error
    event.execution_until = event.execution_token = event.claimed_until = event.claim_token = None
    state.retry_count = event.execution_failures
    state.error_message, state.failed_stage, state.updated_at = error, event.event_type, utcnow()
    if retryable and max(event.execution_starts, event.execution_failures) < MAX_ATTEMPTS:
        event.status = "PENDING"
        event.next_attempt_at = utcnow() + timedelta(seconds=backoff(event.execution_failures))
        if event.event_type == "explanation":
            state.enrichment_state = "RETRYING"
    else:
        event.status = "FAILED"
        if event.event_type == "ingestion":
            state.ingestion_state = state.rca_state = "FAILED"
            refresh_requests(db, state.trace_id)
        else:
            state.enrichment_state = "FAILED"


def fail_event(event_id, error, retryable=True, factory=SessionLocal, execution_token=None):
    with factory() as db:
        event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
        # Execution owners must match exactly. An unowned caller cannot cancel a live claim.
        if execution_token is not None:
            if event.execution_token != execution_token:
                return
        elif event.execution_token or event.claim_token:
            return
        if not event.processed_at and event.status != "FAILED":
            record_failure(db, event, error, retryable)
            db.commit()


def reconcile(factory=SessionLocal, limit=100):
    now = utcnow()
    revision = OutboxEvent.payload["revision"].as_integer()
    generation = func.coalesce(OutboxEvent.payload["generation"].as_integer(), 0)
    with factory() as db:
        ids = [x[0] for x in db.query(OutboxEvent.event_id).join(TraceProcessing, TraceProcessing.trace_id == OutboxEvent.aggregate_id).filter(
            OutboxEvent.processed_at.is_(None), or_(
                and_(OutboxEvent.status == "CLAIMED", OutboxEvent.claimed_until < now),
                and_(OutboxEvent.status == "DELIVERED", OutboxEvent.delivered_at < now - timedelta(seconds=OUTBOX_LEASE_SECONDS)),
                OutboxEvent.execution_until < now,
                TraceProcessing.data_revision != revision,
                and_(OutboxEvent.event_type == "ingestion", TraceProcessing.analysis_revision >= revision),
                and_(OutboxEvent.event_type == "explanation", or_(TraceProcessing.enrichment_generation != generation,
                    and_(TraceProcessing.enrichment_revision == revision, TraceProcessing.enrichment_completed_generation >= generation)))
            )).order_by(OutboxEvent.event_id).limit(limit)]
    count = 0
    # One event/trace transaction at a time: no inconsistent multi-trace lock ordering.
    for event_id in ids:
        with factory() as db:
            event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update(skip_locked=True).first()
            if event is None or event.processed_at:
                continue
            state = db.query(TraceProcessing).filter_by(trace_id=event.aggregate_id).with_for_update().one()
            if satisfied(event, state):
                finish(event)
            elif event.execution_until and event.execution_until > now:
                continue
            elif event.execution_token:
                record_failure(db, event, "ExecutionLeaseExpired", True)
            elif ((event.status == "CLAIMED" and event.claimed_until and event.claimed_until < now) or
                  (event.status == "DELIVERED" and event.delivered_at and event.delivered_at < now - timedelta(seconds=OUTBOX_LEASE_SECONDS))):
                event.delivery_recoveries += 1
                event.status, event.next_attempt_at = "PENDING", now
                event.claim_token = event.claimed_until = None
                event.last_error = "DeliveryRecovery"  # no execution budget spent while merely queued
            else:
                continue
            db.commit(); count += 1
    return count


def retry_failed(event_id, factory=SessionLocal):
    with factory() as db:
        event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
        state = db.query(TraceProcessing).filter_by(trace_id=event.aggregate_id).with_for_update().one()
        if event.status != "FAILED" or satisfied(event, state):
            raise ValueError("Only unresolved failed work for the current revision/generation can be retried")
        event.status, event.next_attempt_at = "PENDING", utcnow()
        event.execution_starts = event.execution_failures = event.execution_attempts = 0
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
    parser = argparse.ArgumentParser(description="Reconcile abandoned work or retry a corrected terminal failure")
    parser.add_argument("--retry-event")
    args = parser.parse_args()
    retry_failed(args.retry_event) if args.retry_event else reconcile()
