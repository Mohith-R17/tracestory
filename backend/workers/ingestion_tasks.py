import logging
from backend.database import SessionLocal
from backend.models import OutboxEvent, TraceProcessing
from backend.services.processing import analyze, refresh_requests
from backend.workers.celery_app import celery_app
from backend.workers.ownership import acquire, owns, satisfied, finish

logger = logging.getLogger(__name__)


def process_ingestion(event_id, factory=SessionLocal):
    token, disposition = acquire(event_id, factory)
    if token is None:
        return disposition
    try:
        with factory() as db:
            event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
            if not owns(event, token):
                return {"lease_lost": True}
            state = db.query(TraceProcessing).filter_by(trace_id=event.aggregate_id).with_for_update().one()
            if satisfied(event, state):
                finish(event); refresh_requests(db, state.trace_id); db.commit()
                return {"stale": True}
            analyze(db, state)
            finish(event)
            db.commit()
            return {"revision": state.analysis_revision}
    except Exception as exc:
        from backend.workers.reconciliation import fail_event
        fail_event(event_id, type(exc).__name__, not isinstance(exc, ValueError), factory, execution_token=token)
        raise


@celery_app.task(name="tracestory.ingestion", bind=True)
def ingestion_task(self, event_id):
    try:
        return process_ingestion(event_id)
    except Exception as exc:
        logger.error("Ingestion execution failed event=%s type=%s", event_id, type(exc).__name__)
        return {"error": type(exc).__name__}
