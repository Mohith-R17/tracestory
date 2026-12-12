from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models import Span, TraceSummary, TraceProcessing
from backend.services.summarizer import generate_summary, generate_comparison
from backend.services import cache
from pydantic import BaseModel
import logging
logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("/summary/{trace_id}")
def get_summary(trace_id: str, db: Session = Depends(get_db)):
    try:
        state = db.get(TraceProcessing, trace_id)
        if state and (state.is_partial or state.analysis_revision < state.data_revision):
            return {"trace_id": trace_id, "summary": None, "pending": True}
        key = cache.summary_key(state)
        cached = cache.get(key)
        if cached:
            return cached
        existing = db.query(TraceSummary).filter(TraceSummary.trace_id == trace_id).first()
        if existing:
            result = {"trace_id": trace_id, "summary": existing.summary, "source": state.summary_source if state else None}
            cache.put(key, result)
            return result

        spans = db.query(Span).filter(Span.trace_id == trace_id).all()
        if not spans:
            return {"error": "Trace not found"}

        summary_text = generate_summary(spans)

        db_summary = TraceSummary(
            trace_id=trace_id,
            summary=summary_text,
            root_service=spans[0].service_name,
            total_duration_ms=sum(s.duration_ms for s in spans),
            has_error=str(any(s.status == "ERROR" for s in spans)),
            category=spans[0].category
        )
        db.add(db_summary)
        db.commit()
        return {"trace_id": trace_id, "summary": summary_text}
    except Exception as e:
        logger.error("get_summary failed type=%s", type(e).__name__)
        return {"error": "Failed to retrieve or generate trace summary"}


@router.post("/summary/{trace_id}/regenerate")
def regenerate_summary(trace_id: str, db: Session = Depends(get_db)):
    from uuid import uuid4
    from backend.models import OutboxEvent
    from backend.messaging.outbox import utcnow
    state = db.query(TraceProcessing).filter_by(trace_id=trace_id).with_for_update().first()
    if state:
        if state.analysis_revision != state.data_revision:
            return {"trace_id": trace_id, "summary": None, "pending": True}
        event_id = str(uuid4())
        state.enrichment_generation += 1
        db.add(OutboxEvent(event_id=event_id, event_type="explanation", aggregate_id=trace_id,
            payload={"trace_id": trace_id, "revision": state.data_revision, "regenerate": True,
                     "generation": state.enrichment_generation},
            status="PENDING", next_attempt_at=utcnow()))
        state.enrichment_state, state.updated_at = "PENDING", utcnow()
        current = db.get(TraceSummary, trace_id)
        text = current.summary if current else None
        db.commit()
        return {"trace_id": trace_id, "summary": text, "pending": True}
    spans = db.query(Span).filter_by(trace_id=trace_id).all()
    if not spans:
        return {"error": "Trace not found"}
    text = generate_summary(spans)
    current = db.get(TraceSummary, trace_id)
    if current is None:
        current = TraceSummary(trace_id=trace_id)
        db.add(current)
    current.summary, current.root_service = text, spans[0].service_name
    current.total_duration_ms = sum(s.duration_ms for s in spans)
    current.has_error, current.category = str(any(s.status == "ERROR" for s in spans)), spans[0].category
    db.commit()
    return {"trace_id": trace_id, "summary": text}


class CompareRequest(BaseModel):
    trace_id_a: str
    trace_id_b: str

@router.post("/compare")
def compare_traces(payload: CompareRequest, db: Session = Depends(get_db)):
    try:
        for trace_id in (payload.trace_id_a, payload.trace_id_b):
            state = db.get(TraceProcessing, trace_id)
            if state and (state.is_partial or state.data_revision != state.analysis_revision):
                return {"pending": True, "comparison": "Trace analysis is still processing"}
        spans_a = db.query(Span).filter(Span.trace_id == payload.trace_id_a).all()
        spans_b = db.query(Span).filter(Span.trace_id == payload.trace_id_b).all()

        if not spans_a or not spans_b:
            return {"error": "One or both traces not found"}

        summary_a = db.query(TraceSummary).filter(TraceSummary.trace_id == payload.trace_id_a).first()
        summary_b = db.query(TraceSummary).filter(TraceSummary.trace_id == payload.trace_id_b).first()

        text_a = summary_a.summary if summary_a else generate_summary(spans_a)
        text_b = summary_b.summary if summary_b else generate_summary(spans_b)

        cat_a = spans_a[0].category if spans_a else "general"
        cat_b = spans_b[0].category if spans_b else "general"

        comparison = generate_comparison(spans_a, spans_b, text_a, text_b, cat_a, cat_b)

        return {
            "trace_id_a": payload.trace_id_a,
            "trace_id_b": payload.trace_id_b,
            "summary_a": text_a,
            "summary_b": text_b,
            "comparison": comparison
        }
    except Exception as e:
        logger.error("compare_traces failed type=%s", type(e).__name__)
        return {"error": "Failed to compare traces"}
