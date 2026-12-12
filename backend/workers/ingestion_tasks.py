from backend.database import SessionLocal
from backend.models import OutboxEvent, TraceProcessing
from backend.messaging.outbox import utcnow
from backend.services.processing import analyze, refresh_requests
from backend.services.trace_assembly import ready_at
from backend.workers.celery_app import celery_app
import logging

logger = logging.getLogger(__name__)


def process_ingestion(event_id, factory=SessionLocal):
    with factory() as db:
        event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
        if event.processed_at or event.status == "FAILED":
            return {"duplicate": True}
        state = db.query(TraceProcessing).filter_by(trace_id=event.aggregate_id).with_for_update().one()
        revision = event.payload["revision"]
        if revision != state.data_revision or state.analysis_revision >= revision:
            event.processed_at, event.status = utcnow(), "COMPLETED"
            refresh_requests(db, state.trace_id)
            db.commit()
            return {"stale": True}
        state.ingestion_state = "PROCESSING"
        state.updated_at = utcnow()
        due = ready_at(state)
        if due > utcnow():
            event.status, event.next_attempt_at = "PENDING", due
            event.claimed_until = event.claim_token = None
            refresh_requests(db, state.trace_id)
            db.commit()
            return {"assembling": True}
        state.rca_state = "PROCESSING"
        analyze(db, state)
        event.processed_at, event.status = utcnow(), "COMPLETED"
        db.commit()
        return {"revision": revision}


@celery_app.task(name="tracestory.ingestion", bind=True)
def ingestion_task(self, event_id):
    try:
        return process_ingestion(event_id)
    except Exception as exc:
        logger.error("Ingestion execution failed event=%s type=%s", event_id, type(exc).__name__)
        from backend.workers.reconciliation import fail_event
        fail_event(event_id, type(exc).__name__, retryable=not isinstance(exc, ValueError))
        return {"error": type(exc).__name__}
