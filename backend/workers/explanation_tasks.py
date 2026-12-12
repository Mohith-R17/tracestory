from datetime import timedelta
from uuid import uuid4
from backend.services.llm import LLMResult
from backend.database import SessionLocal
from backend.config import OUTBOX_LEASE_SECONDS
from backend.models import OutboxEvent, TraceProcessing, Span, TraceSummary, Incident
from backend.messaging.outbox import utcnow
from backend.services.summarizer import summary_result, classification_result
from backend.services.explanations import explanation_result
from backend.workers.celery_app import celery_app
import logging

logger = logging.getLogger(__name__)


def process_explanation(event_id, factory=SessionLocal):
    token = str(uuid4())
    try:
        return execute_explanation(event_id, factory, token)
    except Exception as exc:
        from backend.workers.reconciliation import fail_event
        logger.error("Enrichment execution failed event=%s type=%s", event_id, type(exc).__name__)
        fail_event(event_id, type(exc).__name__, retryable=not isinstance(exc, ValueError),
                   factory=factory, execution_token=token)
        return {"error": type(exc).__name__}


def execute_explanation(event_id, factory, token):
    now = utcnow()
    with factory() as db:
        event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
        if event.processed_at or event.status == "FAILED" or (event.execution_until and event.execution_until > now):
            return {"duplicate": True}
        trace_id, revision = event.aggregate_id, event.payload["revision"]
        state = db.query(TraceProcessing).filter_by(trace_id=trace_id).with_for_update().one()
        if (state.data_revision != revision or state.analysis_revision != revision
                or state.enrichment_generation != event.payload.get("generation", 0)):
            event.processed_at, event.status = now, "COMPLETED"
            db.commit()
            return {"stale": True}
        event.execution_token, event.execution_until = token, now + timedelta(seconds=OUTBOX_LEASE_SECONDS)
        state.enrichment_state, state.updated_at = "PROCESSING", now
        # Detached serializable snapshot; no database transaction spans provider I/O.
        spans = [{key: getattr(s, key) for key in ("span_id", "trace_id", "parent_id", "service_name", "operation_name", "duration_ms", "status", "attributes", "category")}
                 for s in db.query(Span).filter_by(trace_id=trace_id).all()]
        candidate, outcome = state.root_candidate, state.analysis_outcome
        saved_summary = db.get(TraceSummary, trace_id).summary if state.summary_source == "groq" else None
        saved_incident = db.get(Incident, trace_id)
        saved_explanation = saved_incident.explanation if saved_incident and state.explanation_source == "groq" else None
        saved_category = state.category_recommendation if state.category_source == "groq" else None
        regenerate = event.payload.get("regenerate", False)
        db.commit()
    summary = LLMResult(True, saved_summary, "groq") if saved_summary and not regenerate else summary_result(spans)
    explanation = None
    if outcome == "incident":
        explanation = (LLMResult(True, saved_explanation, "groq") if saved_explanation and not regenerate
                       else explanation_result(candidate, sum(s["duration_ms"] for s in spans),
                                               any(s["status"] == "ERROR" for s in spans)))
    category = LLMResult(True, saved_category, "groq") if saved_category else classification_result(spans)
    results = [summary, category] + ([explanation] if explanation else [])
    with factory() as db:
        event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
        if event.execution_token != token:
            return {"lease_lost": True}
        state = db.query(TraceProcessing).filter_by(trace_id=trace_id).with_for_update().one()
        if (state.data_revision != revision or state.analysis_revision != revision
                or state.enrichment_generation != event.payload.get("generation", 0)):
            event.processed_at, event.status = utcnow(), "COMPLETED"
            event.execution_token = event.execution_until = None
            db.commit()
            return {"stale": True}
        if summary.success:
            db.get(TraceSummary, trace_id).summary = summary.output
            state.summary_source = summary.source
        if explanation and explanation.success:
            incident = db.get(Incident, trace_id)
            if incident:
                incident.explanation = explanation.output
                state.explanation_source = explanation.source
        if category.success:
            # Advisory only: changing the baseline category would require another analysis revision.
            state.category_recommendation, state.category_source = category.output, category.source
        retryable = next((r for r in results if r.retryable), None)
        event.execution_until = event.execution_token = None
        state.updated_at = utcnow()
        if retryable:
            from backend.workers.reconciliation import record_failure
            record_failure(db, event, retryable.error, True)
        else:
            failures = [r.error for r in results if r.error]
            if failures:
                from backend.workers.reconciliation import record_failure
                record_failure(db, event, failures[0], False)
            else:
                event.processed_at, event.status = utcnow(), "COMPLETED"
                state.enrichment_state = "COMPLETED"
                state.error_message = state.failed_stage = None
        db.commit()
        return {"revision": revision, "source": state.explanation_source}


@celery_app.task(name="tracestory.explanation", bind=True)
def explanation_task(self, event_id):
    try:
        return process_explanation(event_id)
    except Exception as exc:
        # If SQL itself is unavailable, the delivered outbox event remains recoverable.
        logger.error("Enrichment recovery unavailable event=%s type=%s", event_id, type(exc).__name__)
        raise
